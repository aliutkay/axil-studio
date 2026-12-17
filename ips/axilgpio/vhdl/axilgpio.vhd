--------------------------------------------------------------------------------
-- Entity      : axilgpio
-- Standard    : VHDL-93
-- Translated  : from ips/axilgpio/hdl/axilgpio.v. The 1:1 translation (proven
--               equal to the Verilog, tests/test_gpio_vhdl.py) is
--               ref/axilgpio.vhd.
--               The formal section of the Verilog original is not translated.
-- Reset       : docs/RESET_STANDARD.md (roadmap step 2.2), checked equal to
--               ref/ after reset (ips/axilgpio/vhdl/verif/gpio_reset_v3.py).
--               S_AXI_ARESETN comes from a reset bridge (RST-01) and is the
--               asynchronous active-low reset of all control-path and
--               pin-driving registers, and the rst_n of skidbuffer instances
--               (no inverted i_reset, RST-04, RST-21):
--                 axil_awready (not OPT_SKIDBUFFER), axil_bvalid,
--                 axil_read_valid : AXI handshake control, async reset to '0'
--                                   (RST-09, RST-21).
--                 r_gpio          : drives output pins o_gpio, async reset to
--                                   C_DEFAULT_GPIO (DEFAULT_OUTPUT(NOUT-1 downto 0)
--                                   zero-extended to 32 bits, RST-08, RST-09,
--                                   RST-12, RST-19); upper bits 31 downto NOUT
--                                   stay '0' when NOUT < 32.
--                 r_int (NIN > 0) : drives output interrupt pin o_int, async
--                                   reset to '0' (RST-09, RST-19).
--                 q_gpio, qq_gpio, last_gpio (NIN > 0) : 2-FF input CDC
--                                   synchronizer and edge-detection history
--                                   feeding IN_DATA and toggled, async reset to
--                                   '0' (RST-09).
--                 toggled, r_mask (NIN > 0) : change-detection W1C flags (W1C
--                                   clear stays synchronous, RST-14) and
--                                   interrupt mask register, async reset to '0'
--                                   (RST-09).
--                 axil_read_data  : split by OPT_LOWPOWER (reset branch tests
--                                   only S_AXI_ARESETN, RST-13): async reset to
--                                   zero when OPT_LOWPOWER is true, clock-only
--                                   unreset datapath when false (RST-11, RST-12).
--               No := initial values on any signal (RST-07).
--
-- Original    : axilgpio.v of WB2AXIPSP (bus bridges and other odds and ends)
-- Purpose     : A simple and basic AXI-lite input and output module.
--
-- Registers (byte address):
--    0  LOAD    write: overwrite the output bits
--    4  SET     write: OUTPUT[k] = OLD[k] or NEW[k]
--    8  CLEAR   write: OUTPUT[k] = OLD[k] and not NEW[k]
--   12  TOGGLE  write: OUTPUT[k] = OLD[k] xor NEW[k]
--   Present only if NIN > 0 (otherwise the first four repeat):
--   16  input data, after a two-register CDC
--   20  input toggle detection; write '1' to clear a bit
--   24  input interrupt mask (a set bit enables the interrupt of that input)
--   28  active interrupts: toggled and mask
--   o_int is high if any bit of the active interrupt register is high.
--
-- Generics    : C_AXI_ADDR_WIDTH  AXI-lite address width (at least 5)
--               C_AXI_DATA_WIDTH  fixed at 32 (do not override)
--               OPT_SKIDBUFFER    skid buffers on AW / W / AR (100 % throughput)
--               OPT_LOWPOWER      RDATA is zero while RVALID is low
--               NOUT              number of output bits (1 .. 32)
--               NIN               number of input bits (0 .. 32)
--               DEFAULT_OUTPUT    output bits after reset (low NOUT bits used)
--
-- Creator     : Dan Gisselquist, Ph.D., Gisselquist Technology, LLC
--------------------------------------------------------------------------------
-- Copyright (C) 2019-2025, Gisselquist Technology, LLC
--
-- This file is part of the WB2AXIP project.
--
-- The WB2AXIP project contains free software and gateware, licensed under the
-- Apache License, Version 2.0 (the "License"). You may not use this project,
-- or this file, except in compliance with the License. You may obtain a copy
-- of the License at
--
--     http://www.apache.org/licenses/LICENSE-2.0
--
-- Unless required by applicable law or agreed to in writing, software
-- distributed under the License is distributed on an "AS IS" BASIS, WITHOUT
-- WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied. See the
-- License for the specific language governing permissions and limitations
-- under the License.
--
-- VHDL-93 translation for AXIL Studio; it is a derived work under the same
-- licence.
--------------------------------------------------------------------------------

library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

entity axilgpio is
    generic (
        C_AXI_ADDR_WIDTH : positive range 5 to 32   := 5;
        C_AXI_DATA_WIDTH : positive range 32 to 32  := 32;
        OPT_SKIDBUFFER   : boolean                  := true;
        OPT_LOWPOWER     : boolean                  := false;
        NOUT             : positive range 1 to 32   := 30;
        NIN              : natural  range 0 to 32   := 5;
        DEFAULT_OUTPUT   : std_logic_vector(31 downto 0) := (others => '0')
    );
    port (
        S_AXI_ACLK    : in  std_logic;
        S_AXI_ARESETN : in  std_logic;
        -- AXI-lite interface
        S_AXI_AWVALID : in  std_logic;
        S_AXI_AWREADY : out std_logic;
        S_AXI_AWADDR  : in  std_logic_vector(C_AXI_ADDR_WIDTH-1 downto 0);
        S_AXI_AWPROT  : in  std_logic_vector(2 downto 0);
        --
        S_AXI_WVALID  : in  std_logic;
        S_AXI_WREADY  : out std_logic;
        S_AXI_WDATA   : in  std_logic_vector(C_AXI_DATA_WIDTH-1 downto 0);
        S_AXI_WSTRB   : in  std_logic_vector(C_AXI_DATA_WIDTH/8-1 downto 0);
        --
        S_AXI_BVALID  : out std_logic;
        S_AXI_BREADY  : in  std_logic;
        S_AXI_BRESP   : out std_logic_vector(1 downto 0);
        --
        S_AXI_ARVALID : in  std_logic;
        S_AXI_ARREADY : out std_logic;
        S_AXI_ARADDR  : in  std_logic_vector(C_AXI_ADDR_WIDTH-1 downto 0);
        S_AXI_ARPROT  : in  std_logic_vector(2 downto 0);
        --
        S_AXI_RVALID  : out std_logic;
        S_AXI_RREADY  : in  std_logic;
        S_AXI_RDATA   : out std_logic_vector(C_AXI_DATA_WIDTH-1 downto 0);
        S_AXI_RRESP   : out std_logic_vector(1 downto 0);
        --
        o_gpio        : out std_logic_vector(NOUT-1 downto 0);
        -- Verilog: [((NIN>0) ? (NIN-1):0):0]. The integer division term is 1
        -- only for NIN = 0, so the port is one bit wide (and unused) then.
        i_gpio        : in  std_logic_vector(NIN - 1 + 1/(NIN + 1) downto 0);
        o_int         : out std_logic
    );
end entity axilgpio;

architecture rtl of axilgpio is

    -- clog2(C_AXI_DATA_WIDTH) - 3; the data width is fixed at 32
    constant ADDRLSB : natural := 2;
    constant AW      : positive := C_AXI_ADDR_WIDTH - ADDRLSB;

    -- Replace the bytes of prior_data whose strobe is set with new_data
    function apply_wstrb(prior_data : std_logic_vector(31 downto 0);
                         new_data   : std_logic_vector(31 downto 0);
                         wstrb      : std_logic_vector(3 downto 0))
        return std_logic_vector is
        variable r : std_logic_vector(31 downto 0);
    begin
        for k in 0 to 3 loop
            if wstrb(k) = '1' then
                r(k*8+7 downto k*8) := new_data(k*8+7 downto k*8);
            else
                r(k*8+7 downto k*8) := prior_data(k*8+7 downto k*8);
            end if;
        end loop;
        return r;
    end function;

    -- Zero-extend a vector of up to 32 bits to 32 bits
    function zext32(v : std_logic_vector) return std_logic_vector is
        variable r : std_logic_vector(31 downto 0) := (others => '0');
        variable n : std_logic_vector(v'length-1 downto 0);
    begin
        n := v;
        r(v'length-1 downto 0) := n;
        return r;
    end function;

    constant C_DEFAULT_GPIO : std_logic_vector(31 downto 0) := zext32(DEFAULT_OUTPUT(NOUT-1 downto 0));

    function or_reduce(v : std_logic_vector) return std_logic is
        variable r : std_logic := '0';
    begin
        for k in v'range loop
            r := r or v(k);
        end loop;
        return r;
    end function;

    signal axil_write_ready : std_logic;
    signal awskd_addr       : std_logic_vector(AW-1 downto 0);
    signal wskd_data        : std_logic_vector(31 downto 0);
    signal wskd_strb        : std_logic_vector(3 downto 0);
    signal axil_bvalid      : std_logic;

    signal axil_read_ready  : std_logic;
    signal arskd_addr       : std_logic_vector(AW-1 downto 0);
    signal axil_read_data   : std_logic_vector(31 downto 0);
    signal next_read_data   : std_logic_vector(31 downto 0);
    signal axil_read_valid  : std_logic;

    signal r_gpio           : std_logic_vector(31 downto 0);
    signal ck_gpio          : std_logic_vector(31 downto 0);
    signal ck_toggled       : std_logic_vector(31 downto 0);
    signal w_mask           : std_logic_vector(31 downto 0);
    signal int_toggled      : std_logic_vector(31 downto 0);
    signal wskd_gpio        : std_logic_vector(31 downto 0);

begin

    ----------------------------------------------------------------------------
    -- Write signaling
    ----------------------------------------------------------------------------
    skidbuffer_write : if OPT_SKIDBUFFER generate
        signal awskd_valid : std_logic;
        signal wskd_valid  : std_logic;
        signal w_in        : std_logic_vector(35 downto 0);
        signal w_out       : std_logic_vector(35 downto 0);
    begin
        axilawskid : entity work.skidbuffer
            generic map (OPT_LOWPOWER => OPT_LOWPOWER, OPT_OUTREG => false,
                         DW => AW)
            port map (i_clk => S_AXI_ACLK, rst_n => S_AXI_ARESETN,
                      i_valid => S_AXI_AWVALID, o_ready => S_AXI_AWREADY,
                      i_data => S_AXI_AWADDR(C_AXI_ADDR_WIDTH-1 downto ADDRLSB),
                      o_valid => awskd_valid, i_ready => axil_write_ready,
                      o_data => awskd_addr);

        w_in <= S_AXI_WDATA & S_AXI_WSTRB;

        axilwskid : entity work.skidbuffer
            generic map (OPT_LOWPOWER => OPT_LOWPOWER, OPT_OUTREG => false,
                         DW => 36)
            port map (i_clk => S_AXI_ACLK, rst_n => S_AXI_ARESETN,
                      i_valid => S_AXI_WVALID, o_ready => S_AXI_WREADY,
                      i_data => w_in,
                      o_valid => wskd_valid, i_ready => axil_write_ready,
                      o_data => w_out);

        wskd_data <= w_out(35 downto 4);
        wskd_strb <= w_out(3 downto 0);

        axil_write_ready <= awskd_valid and wskd_valid
                            and ((not axil_bvalid) or S_AXI_BREADY);
    end generate;

    simple_writes : if not OPT_SKIDBUFFER generate
        signal axil_awready : std_logic;
    begin
        awready_proc : process (S_AXI_ACLK, S_AXI_ARESETN)
        begin
            if S_AXI_ARESETN = '0' then
                axil_awready <= '0';
            elsif rising_edge(S_AXI_ACLK) then
                axil_awready <= (not axil_awready)
                                and (S_AXI_AWVALID and S_AXI_WVALID)
                                and ((not axil_bvalid) or S_AXI_BREADY);
            end if;
        end process awready_proc;

        S_AXI_AWREADY    <= axil_awready;
        S_AXI_WREADY     <= axil_awready;
        awskd_addr       <= S_AXI_AWADDR(C_AXI_ADDR_WIDTH-1 downto ADDRLSB);
        wskd_data        <= S_AXI_WDATA;
        wskd_strb        <= S_AXI_WSTRB;
        axil_write_ready <= axil_awready;
    end generate;

    bvalid_proc : process (S_AXI_ACLK, S_AXI_ARESETN)
    begin
        if S_AXI_ARESETN = '0' then
            axil_bvalid <= '0';
        elsif rising_edge(S_AXI_ACLK) then
            if axil_write_ready = '1' then
                axil_bvalid <= '1';
            elsif S_AXI_BREADY = '1' then
                axil_bvalid <= '0';
            end if;
        end if;
    end process bvalid_proc;

    S_AXI_BVALID <= axil_bvalid;
    S_AXI_BRESP  <= "00";

    ----------------------------------------------------------------------------
    -- Read signaling
    ----------------------------------------------------------------------------
    skidbuffer_read : if OPT_SKIDBUFFER generate
        signal arskd_valid : std_logic;
    begin
        axilarskid : entity work.skidbuffer
            generic map (OPT_LOWPOWER => OPT_LOWPOWER, OPT_OUTREG => false,
                         DW => AW)
            port map (i_clk => S_AXI_ACLK, rst_n => S_AXI_ARESETN,
                      i_valid => S_AXI_ARVALID, o_ready => S_AXI_ARREADY,
                      i_data => S_AXI_ARADDR(C_AXI_ADDR_WIDTH-1 downto ADDRLSB),
                      o_valid => arskd_valid, i_ready => axil_read_ready,
                      o_data => arskd_addr);

        axil_read_ready <= arskd_valid
                           and ((not axil_read_valid) or S_AXI_RREADY);
    end generate;

    simple_reads : if not OPT_SKIDBUFFER generate
    begin
        arskd_addr      <= S_AXI_ARADDR(C_AXI_ADDR_WIDTH-1 downto ADDRLSB);
        S_AXI_ARREADY   <= not axil_read_valid;
        axil_read_ready <= S_AXI_ARVALID and (not axil_read_valid);
    end generate;

    rvalid_proc : process (S_AXI_ACLK, S_AXI_ARESETN)
    begin
        if S_AXI_ARESETN = '0' then
            axil_read_valid <= '0';
        elsif rising_edge(S_AXI_ACLK) then
            if axil_read_ready = '1' then
                axil_read_valid <= '1';
            elsif S_AXI_RREADY = '1' then
                axil_read_valid <= '0';
            end if;
        end if;
    end process rvalid_proc;

    S_AXI_RVALID <= axil_read_valid;
    S_AXI_RDATA  <= axil_read_data;
    S_AXI_RRESP  <= "00";

    ----------------------------------------------------------------------------
    -- AXI-lite register logic
    ----------------------------------------------------------------------------
    wskd_gpio <= apply_wstrb(r_gpio, wskd_data, wskd_strb);

    -- r_gpio, o_gpio (pin-driving register, RST-08, RST-09, RST-19)
    gpio_out_proc : process (S_AXI_ACLK, S_AXI_ARESETN)
        variable sel : std_logic_vector(2 downto 0);
    begin
        if S_AXI_ARESETN = '0' then
            r_gpio <= C_DEFAULT_GPIO;
        elsif rising_edge(S_AXI_ACLK) then
            if axil_write_ready = '1' then
                sel := '0' & awskd_addr(1 downto 0);
                if NIN > 0 then
                    sel(2) := awskd_addr(2);
                end if;
                case sel is
                    when "000" =>
                        r_gpio <= wskd_gpio;
                    when "001" =>       -- SET
                        for k in 0 to 3 loop
                            if wskd_strb(k) = '1' then
                                r_gpio(k*8+7 downto k*8) <= r_gpio(k*8+7 downto k*8)
                                                            or wskd_data(k*8+7 downto k*8);
                            end if;
                        end loop;
                    when "010" =>       -- CLEAR
                        for k in 0 to 3 loop
                            if wskd_strb(k) = '1' then
                                r_gpio(k*8+7 downto k*8) <= r_gpio(k*8+7 downto k*8)
                                                            and not wskd_data(k*8+7 downto k*8);
                            end if;
                        end loop;
                    when "011" =>       -- TOGGLE
                        for k in 0 to 3 loop
                            if wskd_strb(k) = '1' then
                                r_gpio(k*8+7 downto k*8) <= r_gpio(k*8+7 downto k*8)
                                                            xor wskd_data(k*8+7 downto k*8);
                            end if;
                        end loop;
                    when others =>      -- input registers
                        null;
                end case;
            end if;

            if NOUT < 32 then
                r_gpio(31 downto NOUT) <= (others => '0');
            end if;
        end if;
    end process gpio_out_proc;

    o_gpio <= r_gpio(NOUT-1 downto 0);

    ----------------------------------------------------------------------------
    -- i_gpio -> ck_gpio, change detection -> ck_toggled, r_mask, o_int
    ----------------------------------------------------------------------------
    input_handling : if NIN > 0 generate
        signal last_gpio  : std_logic_vector(NIN-1 downto 0);
        signal qq_gpio    : std_logic_vector(NIN-1 downto 0);
        signal q_gpio     : std_logic_vector(NIN-1 downto 0);
        signal toggled    : std_logic_vector(NIN-1 downto 0);
        signal r_mask     : std_logic_vector(NIN-1 downto 0);
        signal r_int      : std_logic;
        signal wstrb_mask : std_logic_vector(31 downto 0);
    begin
        -- r_int (interrupt pin register, RST-09, RST-19)
        int_proc : process (S_AXI_ACLK, S_AXI_ARESETN)
        begin
            if S_AXI_ARESETN = '0' then
                r_int <= '0';
            elsif rising_edge(S_AXI_ACLK) then
                r_int <= or_reduce(r_mask and toggled);
            end if;
        end process int_proc;

        -- Two clock CDC: last_gpio, qq_gpio, q_gpio (RST-09)
        input_sync_proc : process (S_AXI_ACLK, S_AXI_ARESETN)
        begin
            if S_AXI_ARESETN = '0' then
                last_gpio <= (others => '0');
                qq_gpio   <= (others => '0');
                q_gpio    <= (others => '0');
            elsif rising_edge(S_AXI_ACLK) then
                last_gpio <= qq_gpio;
                qq_gpio   <= q_gpio;
                q_gpio    <= i_gpio(NIN-1 downto 0);
            end if;
        end process input_sync_proc;

        -- toggled (W1C clear is synchronous, RST-09, RST-14)
        toggled_proc : process (S_AXI_ACLK, S_AXI_ARESETN)
        begin
            if S_AXI_ARESETN = '0' then
                toggled <= (others => '0');
            elsif rising_edge(S_AXI_ACLK) then
                for ik in 0 to NIN-1 loop
                    if axil_write_ready = '1' and unsigned(awskd_addr) = 5
                       and wskd_strb(ik/8) = '1' and wskd_data(ik) = '1' then
                        toggled(ik) <= '0';
                    end if;
                    if (last_gpio(ik) xor qq_gpio(ik)) = '1' then
                        toggled(ik) <= '1';
                    end if;
                end loop;
            end if;
        end process toggled_proc;

        -- r_mask (configuration register, RST-09)
        wstrb_mask <= apply_wstrb(w_mask, wskd_data, wskd_strb);

        mask_proc : process (S_AXI_ACLK, S_AXI_ARESETN)
        begin
            if S_AXI_ARESETN = '0' then
                r_mask <= (others => '0');
            elsif rising_edge(S_AXI_ACLK) then
                if axil_write_ready = '1' and unsigned(awskd_addr) = 6 then
                    r_mask <= wstrb_mask(NIN-1 downto 0);
                end if;
            end if;
        end process mask_proc;

        ck_gpio     <= zext32(qq_gpio);
        ck_toggled  <= zext32(toggled);
        w_mask      <= zext32(r_mask);
        int_toggled <= zext32(r_mask and toggled);
        o_int       <= r_int;
    end generate;

    no_inputs : if NIN = 0 generate
    begin
        ck_gpio     <= (others => '0');
        ck_toggled  <= (others => '0');
        w_mask      <= (others => '0');
        int_toggled <= (others => '0');
        o_int       <= '0';
    end generate;

    ----------------------------------------------------------------------------
    -- axil_read_data
    ----------------------------------------------------------------------------
    rdata_mux_proc : process (arskd_addr, ck_gpio, ck_toggled, w_mask, int_toggled, r_gpio)
        variable sel : std_logic_vector(2 downto 0);
        variable rd  : std_logic_vector(31 downto 0);
    begin
        rd := (others => '0');
        sel := '0' & arskd_addr(1 downto 0);
        if NIN > 0 then
            sel(2) := arskd_addr(2);
        end if;
        case sel is
            when "100"  => rd := ck_gpio;
            when "101"  => rd := ck_toggled;
            when "110"  => rd := w_mask;
            when "111"  => rd := int_toggled;
            when others => rd(NOUT-1 downto 0) := r_gpio(NOUT-1 downto 0);
        end case;
        next_read_data <= rd;
    end process rdata_mux_proc;

    -- OPT_LOWPOWER: RDATA resets asynchronously to zero (RST-09, RST-13)
    rdata_lowpower : if OPT_LOWPOWER generate
        rdata_proc : process (S_AXI_ACLK, S_AXI_ARESETN)
        begin
            if S_AXI_ARESETN = '0' then
                axil_read_data <= (others => '0');
            elsif rising_edge(S_AXI_ACLK) then
                if axil_read_valid = '0' or S_AXI_RREADY = '1' then
                    if axil_read_ready = '0' then
                        axil_read_data <= (others => '0');
                    else
                        axil_read_data <= next_read_data;
                    end if;
                end if;
            end if;
        end process rdata_proc;
    end generate;

    -- otherwise axil_read_data is unreset datapath, valid with S_AXI_RVALID (RST-11, RST-12)
    rdata_plain : if not OPT_LOWPOWER generate
        rdata_proc : process (S_AXI_ACLK)
        begin
            if rising_edge(S_AXI_ACLK) then
                if axil_read_valid = '0' or S_AXI_RREADY = '1' then
                    axil_read_data <= next_read_data;
                end if;
            end if;
        end process rdata_proc;
    end generate;

end architecture rtl;
