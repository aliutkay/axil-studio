--------------------------------------------------------------------------------
-- Entity      : hbexecaxi
-- Standard    : VHDL-93
-- Translated  : from hdl/v2005/hexbus/hbexecaxi.v. The 1:1 translation (proven
--               equal to the Verilog, tests/test_hexbus_vhdl.py) is
--               ref/hbexecaxi.vhd.
--               The FORMAL section of the Verilog original is not translated.
-- Reset       : docs/RESET_STANDARD.md (roadmap step 3.5), checked equal to
--               ref/ after reset (hdl/vhdl/hexbus/hexbus_reset_v3.py).
--               rst_n comes from the system reset bridge (RST-01, RST-21);
--               i_reset is the synchronous protocol soft reset from hexbus 'T'
--               (RST-14):
--                 axi_awvalid_r, axi_wvalid_r, axi_bready_r, axi_arvalid_r,
--                 axi_rready_r : AXI4-Lite channel handshake control, async
--                             reset to '0' on rst_n = '0' and sync cleared on
--                             i_reset = '1' (RST-09, RST-12, RST-13, RST-14,
--                             RST-21, AXV-05).
--                 newaddr     : address-announcement flag, async reset to '1'
--                             on rst_n = '0' and sync set to '1' on i_reset = '1'
--                             (RST-09, RST-12, RST-14).
--                 axi_awaddr_r, inc : address pointer and auto-increment flag,
--                             async reset to 0 / '0' on rst_n = '0' (init-only
--                             in 1:1, not cleared on soft i_reset; RST-07,
--                             RST-09, RST-12; low 2 bits stay "00" in clocked
--                             branch).
--                 axi_wdata_r : split by OPT_LOWPOWER (reset branch tests only
--                             rst_n, RST-13): async reset to zero on rst_n = '0'
--                             and sync cleared on i_reset = '1' when
--                             OPT_LOWPOWER is true; unreset clock-only datapath
--                             when false (RST-11, RST-12).
--                 rsp_stb_r, rsp_word_r : response strobe and word, async reset
--                             to '1' and RSP_RESET on rst_n = '0' and sync
--                             reset to the same constants on i_reset = '1'
--                             (RST-08, RST-09, RST-12, RST-13, RST-14).
--               No := initial values on any signal (RST-07).
--
-- Original    : hbexecaxi.v (ZipCPU dbgbus)
-- Purpose     : Execute 34-bit hexbus commands over an AXI4-Lite master port
--               and return 34-bit response words.
--
-- Creator     : Dan Gisselquist, Ph.D.
--               Gisselquist Technology, LLC
--------------------------------------------------------------------------------
-- Copyright (C) 2017-2024, Gisselquist Technology, LLC
--
-- This file is part of the hexbus debugging interface.
--
-- The hexbus interface is free software (firmware): you can redistribute it
-- and/or modify it under the terms of the GNU Lesser General Public License
-- as published by the Free Software Foundation, either version 3 of the
-- License, or (at your option) any later version.
--
-- The hexbus interface is distributed in the hope that it will be useful, but
-- WITHOUT ANY WARRANTY; without even the implied warranty of MERCHANTIBILITY or
-- FITNESS FOR A PARTICULAR PURPOSE.  See the GNU Lesser General Public License
-- for more details.
--
-- You should have received a copy of the GNU Lesser General Public License
-- along with this program.  If not, see <http://www.gnu.org/licenses/>.
--
-- License: LGPL, v3, as defined and found on www.gnu.org,
--          http://www.gnu.org/licenses/lgpl.html
--------------------------------------------------------------------------------
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

entity hbexecaxi is
    generic (
        ADDRESS_WIDTH : integer range 2 to 30 := 30;
        OPT_LOWPOWER  : boolean := false
    );
    port (
        i_clk         : in  std_logic;
        rst_n         : in  std_logic;
        i_reset       : in  std_logic;
        i_cmd_stb     : in  std_logic;
        i_cmd_word    : in  std_logic_vector(33 downto 0);
        o_cmd_busy    : out std_logic;
        o_rsp_stb     : out std_logic;
        o_rsp_word    : out std_logic_vector(33 downto 0);
        M_AXI_AWVALID : out std_logic;
        M_AXI_AWREADY : in  std_logic;
        M_AXI_AWADDR  : out std_logic_vector(ADDRESS_WIDTH + 1 downto 0);
        M_AXI_AWPROT  : out std_logic_vector(2 downto 0);
        M_AXI_WVALID  : out std_logic;
        M_AXI_WREADY  : in  std_logic;
        M_AXI_WDATA   : out std_logic_vector(31 downto 0);
        M_AXI_WSTRB   : out std_logic_vector(3 downto 0);
        M_AXI_BVALID  : in  std_logic;
        M_AXI_BREADY  : out std_logic;
        M_AXI_BRESP   : in  std_logic_vector(1 downto 0);
        M_AXI_ARVALID : out std_logic;
        M_AXI_ARREADY : in  std_logic;
        M_AXI_ARADDR  : out std_logic_vector(ADDRESS_WIDTH + 1 downto 0);
        M_AXI_ARPROT  : out std_logic_vector(2 downto 0);
        M_AXI_RVALID  : in  std_logic;
        M_AXI_RREADY  : out std_logic;
        M_AXI_RDATA   : in  std_logic_vector(31 downto 0);
        M_AXI_RRESP   : in  std_logic_vector(1 downto 0)
    );
end entity hbexecaxi;

architecture rtl of hbexecaxi is

    constant CMD_SUB_RD      : std_logic_vector(1 downto 0) := "00";
    constant CMD_SUB_WR      : std_logic_vector(1 downto 0) := "01";
    constant CMD_SUB_ADDR    : std_logic_vector(1 downto 0) := "10";
    constant CMD_SUB_SPECIAL : std_logic_vector(1 downto 0) := "11";

    constant RSP_SUB_DATA    : std_logic_vector(1 downto 0) := "00";
    constant RSP_SUB_ACK     : std_logic_vector(1 downto 0) := "01";
    constant RSP_SUB_ADDR    : std_logic_vector(1 downto 0) := "10";
    constant RSP_SUB_SPECIAL : std_logic_vector(1 downto 0) := "11";

    constant RSP_WRITE_ACKNOWLEDGEMENT : std_logic_vector(33 downto 0) :=
        RSP_SUB_ACK & x"00000000";
    constant RSP_RESET : std_logic_vector(33 downto 0) :=
        RSP_SUB_SPECIAL & "000" & '0' & x"0000000";
    constant RSP_BUS_ERROR : std_logic_vector(33 downto 0) :=
        RSP_SUB_SPECIAL & "001" & '0' & x"0000000";

    signal rsp_word      : std_logic_vector(33 downto 0);
    signal newaddr       : std_logic;
    signal inc           : std_logic;
    signal i_cmd_addr    : std_logic;
    signal i_cmd_wr      : std_logic;
    signal i_cmd_rd      : std_logic;
    signal cmd_busy_w    : std_logic;
    signal axi_awvalid_r : std_logic;
    signal axi_wvalid_r  : std_logic;
    signal axi_bready_r  : std_logic;
    signal axi_arvalid_r : std_logic;
    signal axi_rready_r  : std_logic;
    signal axi_awaddr_r  : unsigned(ADDRESS_WIDTH + 1 downto 0);
    signal axi_wdata_r   : std_logic_vector(31 downto 0);
    signal rsp_stb_r     : std_logic;
    signal rsp_word_r    : std_logic_vector(33 downto 0);

begin

    cmd_busy_w <= axi_bready_r or axi_rready_r;
    o_cmd_busy <= cmd_busy_w;

    i_cmd_addr <= '1' when i_cmd_stb = '1' and cmd_busy_w = '0' and
                  i_cmd_word(33 downto 32) = CMD_SUB_ADDR else '0';
    i_cmd_rd   <= '1' when i_cmd_stb = '1' and cmd_busy_w = '0' and
                  i_cmd_word(33 downto 32) = CMD_SUB_RD else '0';
    i_cmd_wr   <= '1' when i_cmd_stb = '1' and cmd_busy_w = '0' and
                  i_cmd_word(33 downto 32) = CMD_SUB_WR else '0';

    M_AXI_AWVALID <= axi_awvalid_r;
    M_AXI_WVALID  <= axi_wvalid_r;
    M_AXI_BREADY  <= axi_bready_r;
    M_AXI_AWADDR  <= std_logic_vector(axi_awaddr_r);
    M_AXI_AWPROT  <= "000";
    M_AXI_WDATA   <= axi_wdata_r;
    M_AXI_WSTRB   <= "1111";

    M_AXI_ARVALID <= axi_arvalid_r;
    M_AXI_RREADY  <= axi_rready_r;
    M_AXI_ARADDR  <= std_logic_vector(axi_awaddr_r);
    M_AXI_ARPROT  <= "000";

    o_rsp_stb     <= rsp_stb_r;
    o_rsp_word    <= rsp_word_r;

    -- Write channel control: async reset on rst_n = '0', sync soft reset on i_reset (RST-01, RST-09, RST-13, RST-14, RST-21)
    wr_ch_proc : process (i_clk, rst_n)
    begin
        if rst_n = '0' then
            axi_awvalid_r <= '0';
            axi_wvalid_r  <= '0';
            axi_bready_r  <= '0';
        elsif rising_edge(i_clk) then
            if i_reset = '1' then
                axi_awvalid_r <= '0';
                axi_wvalid_r  <= '0';
                axi_bready_r  <= '0';
            elsif axi_bready_r = '1' then
                if M_AXI_BVALID = '1' then
                    axi_bready_r <= '0';
                end if;
                if M_AXI_AWREADY = '1' then
                    axi_awvalid_r <= '0';
                end if;
                if M_AXI_WREADY = '1' then
                    axi_wvalid_r <= '0';
                end if;
            elsif i_cmd_wr = '1' then
                axi_awvalid_r <= '1';
                axi_wvalid_r  <= '1';
                axi_bready_r  <= '1';
            end if;
        end if;
    end process wr_ch_proc;

    -- Read channel control: async reset on rst_n = '0', sync soft reset on i_reset (RST-01, RST-09, RST-13, RST-14, RST-21)
    rd_ch_proc : process (i_clk, rst_n)
    begin
        if rst_n = '0' then
            axi_arvalid_r <= '0';
            axi_rready_r  <= '0';
        elsif rising_edge(i_clk) then
            if i_reset = '1' then
                axi_arvalid_r <= '0';
                axi_rready_r  <= '0';
            elsif axi_rready_r = '1' then
                if M_AXI_ARREADY = '1' then
                    axi_arvalid_r <= '0';
                end if;
                if M_AXI_RVALID = '1' then
                    axi_rready_r <= '0';
                end if;
            elsif i_cmd_rd = '1' then
                axi_arvalid_r <= '1';
                axi_rready_r  <= '1';
            end if;
        end if;
    end process rd_ch_proc;

    -- Address pointer, inc, newaddr: all async reset on rst_n = '0'; only newaddr sync set by i_reset (RST-07, RST-09, RST-12, RST-14)
    addr_proc : process (i_clk, rst_n)
    begin
        if rst_n = '0' then
            axi_awaddr_r <= (others => '0');
            inc          <= '0';
            newaddr      <= '1';
        elsif rising_edge(i_clk) then
            if i_cmd_addr = '1' then
                if i_cmd_word(1) = '0' then
                    axi_awaddr_r <= unsigned(i_cmd_word(ADDRESS_WIDTH + 1 downto 2) & "00");
                else
                    axi_awaddr_r <= unsigned(i_cmd_word(ADDRESS_WIDTH + 1 downto 2) & "00")
                                    + axi_awaddr_r;
                end if;
                inc     <= not i_cmd_word(0);
                newaddr <= '1';
            else
                if (axi_awvalid_r = '1' and M_AXI_AWREADY = '1') or
                   (axi_arvalid_r = '1' and M_AXI_ARREADY = '1') then
                    if inc = '1' then
                        axi_awaddr_r(ADDRESS_WIDTH + 1 downto 2) <=
                            axi_awaddr_r(ADDRESS_WIDTH + 1 downto 2) + 1;
                    end if;
                end if;
                if i_cmd_rd = '1' or i_cmd_wr = '1' then
                    newaddr <= '0';
                end if;
            end if;

            axi_awaddr_r(1 downto 0) <= "00";

            if i_reset = '1' then
                newaddr <= '1';
            end if;
        end if;
    end process addr_proc;

    -- WDATA split by OPT_LOWPOWER (RST-11, RST-12, RST-13)
    wdata_lp_gen : if OPT_LOWPOWER generate
    begin
        wdata_proc : process (i_clk, rst_n)
        begin
            if rst_n = '0' then
                axi_wdata_r <= (others => '0');
            elsif rising_edge(i_clk) then
                if i_reset = '1' then
                    axi_wdata_r <= (others => '0');
                elsif i_cmd_wr = '1' then
                    axi_wdata_r <= i_cmd_word(31 downto 0);
                elsif M_AXI_WREADY = '1' then
                    axi_wdata_r <= (others => '0');
                end if;
            end if;
        end process wdata_proc;
    end generate;

    wdata_nolp_gen : if not OPT_LOWPOWER generate
    begin
        wdata_proc : process (i_clk)
        begin
            if rising_edge(i_clk) then
                if axi_bready_r = '0' then
                    axi_wdata_r <= i_cmd_word(31 downto 0);
                end if;
            end if;
        end process wdata_proc;
    end generate;

    rsp_word_comb : process (
        M_AXI_BVALID, M_AXI_BRESP, M_AXI_RVALID, M_AXI_RRESP, M_AXI_RDATA,
        newaddr, axi_awaddr_r, inc
    )
        variable v_rsp : std_logic_vector(33 downto 0);
    begin
        v_rsp := (others => '0');

        if M_AXI_BVALID = '1' then
            if M_AXI_BRESP(1) = '1' then
                v_rsp(33 downto 28) := RSP_BUS_ERROR(33 downto 28);
            else
                v_rsp(33 downto 32) := RSP_WRITE_ACKNOWLEDGEMENT(33 downto 32);
            end if;
        end if;

        if M_AXI_RVALID = '1' then
            if M_AXI_RRESP(1) = '1' then
                v_rsp(33 downto 28) := v_rsp(33 downto 28) or RSP_BUS_ERROR(33 downto 28);
            else
                v_rsp := v_rsp or (RSP_SUB_DATA & M_AXI_RDATA);
            end if;
        end if;

        if newaddr = '1' then
            v_rsp(33 downto 32) := v_rsp(33 downto 32) or RSP_SUB_ADDR;
            v_rsp(ADDRESS_WIDTH + 1 downto 2) := v_rsp(ADDRESS_WIDTH + 1 downto 2)
                or std_logic_vector(axi_awaddr_r(ADDRESS_WIDTH + 1 downto 2));
            v_rsp(0) := v_rsp(0) or (not inc);
        end if;

        rsp_word <= v_rsp;
    end process rsp_word_comb;

    -- Response strobe and word: async reset on rst_n = '0', sync soft reset on i_reset (RST-01, RST-08, RST-09, RST-12, RST-13, RST-14)
    rsp_reg_proc : process (i_clk, rst_n)
    begin
        if rst_n = '0' then
            rsp_stb_r  <= '1';
            rsp_word_r <= RSP_RESET;
        elsif rising_edge(i_clk) then
            if i_reset = '1' then
                rsp_stb_r  <= '1';
                rsp_word_r <= RSP_RESET;
            else
                rsp_stb_r <= '0';
                if M_AXI_BVALID = '1' or M_AXI_RVALID = '1' then
                    rsp_stb_r <= '1';
                end if;
                if newaddr = '1' and (i_cmd_rd = '1' or i_cmd_wr = '1') then
                    rsp_stb_r <= '1';
                end if;

                if OPT_LOWPOWER and (M_AXI_BVALID = '0' and M_AXI_RVALID = '0') and
                   (newaddr = '0' or (i_cmd_rd = '0' and i_cmd_wr = '0')) then
                    rsp_word_r <= (others => '0');
                else
                    rsp_word_r <= rsp_word;
                end if;
            end if;
        end if;
    end process rsp_reg_proc;

end architecture rtl;
