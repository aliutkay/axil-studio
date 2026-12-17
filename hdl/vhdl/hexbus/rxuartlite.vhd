--------------------------------------------------------------------------------
-- Entity      : rxuartlite
-- Standard    : VHDL-93
-- Translated  : from hdl/v2005/wbuart32/rxuartlite.v. The 1:1 translation
--               (proven equal to the Verilog, tests/test_hexbus_vhdl.py) is
--               ref/rxuartlite.vhd.
--               The FORMAL section of the Verilog original is not translated.
-- Reset       : docs/RESET_STANDARD.md (roadmap step 3.5), checked equal to
--               ref/ after reset (hdl/vhdl/hexbus/hexbus_reset_v3.py).
--               rst_n replaces the synchronous i_reset of the 1:1 version
--               (driven directly by S_AXI_ARESETN in hexbus_axil_top, RST-01,
--               RST-21):
--                 q_uart, qq_uart, ck_uart : 2-FF RX input CDC synchronizer
--                             and edge-history FF, async reset to '1' (idle
--                             line, RST-09); q_uart and qq_uart carry side-by-
--                             side Quartus and Synplify Pro preservation and
--                             synchronizer attributes (RST-24).
--                 chg_counter, half_baud_time, state, baud_counter,
--                 zero_baud_counter, wr_r : control registers, async reset to
--                             C_CHG_MAX, '0', RXUL_IDLE, 0, '1', '0'
--                             (RST-08, RST-09, RST-12, RST-13).
--                 data_reg, data_r : pure 8-bit shift and output datapath
--                             registers, unreset in clock-only processes
--                             (RST-11, RST-12).
--               No := initial values on any signal (RST-07).
--
-- Original    : rxuartlite.v (ZipCPU wbuart32)
-- Purpose     : Receive and decode 8N1 bytes from a single UART RX line.
--
-- Creator     : Dan Gisselquist, Ph.D.
--               Gisselquist Technology, LLC
--------------------------------------------------------------------------------
-- Copyright (C) 2015-2024, Gisselquist Technology, LLC
--
-- This program is free software (firmware): you can redistribute it and/or
-- modify it under the terms of the GNU General Public License as published by
-- the Free Software Foundation, either version 3 of the License, or (at your
-- option) any later version.
--
-- This program is distributed in the hope that it will be useful, but WITHOUT
-- ANY WARRANTY; without even the implied warranty of MERCHANTIBILITY or
-- FITNESS FOR A PARTICULAR PURPOSE.  See the GNU General Public License for
-- more details.
--
-- You should have received a copy of the GNU General Public License along with
-- this program.  If not, see <http://www.gnu.org/licenses/>.
--
-- License: GPL, v3, as defined and found on www.gnu.org,
--          http://www.gnu.org/licenses/gpl.html
--------------------------------------------------------------------------------
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

entity rxuartlite is
    generic (
        TIMER_BITS      : integer range 3 to 24 := 10;
        CLOCKS_PER_BAUD : integer range 4 to 16777215 := 868
    );
    port (
        i_clk     : in  std_logic;
        rst_n     : in  std_logic;
        i_uart_rx : in  std_logic;
        o_wr      : out std_logic;
        o_data    : out std_logic_vector(7 downto 0)
    );
end entity rxuartlite;

architecture rtl of rxuartlite is

    constant RXUL_BIT_ZERO : unsigned(3 downto 0) := x"0";
    constant RXUL_STOP     : unsigned(3 downto 0) := x"8";
    constant RXUL_WAIT     : unsigned(3 downto 0) := x"9";
    constant RXUL_IDLE     : unsigned(3 downto 0) := x"F";

    constant C_CPB : unsigned(TIMER_BITS - 1 downto 0) :=
        to_unsigned(CLOCKS_PER_BAUD, TIMER_BITS);
    constant C_HALF_BAUD : unsigned(TIMER_BITS - 1 downto 0) :=
        '0' & C_CPB(TIMER_BITS - 1 downto 1);
    constant C_CHG_MAX : unsigned(TIMER_BITS - 1 downto 0) := (others => '1');

    signal state             : unsigned(3 downto 0);
    signal baud_counter      : unsigned(TIMER_BITS - 1 downto 0);
    signal zero_baud_counter : std_logic;
    signal q_uart            : std_logic;
    signal qq_uart           : std_logic;
    signal ck_uart           : std_logic;
    signal chg_counter       : unsigned(TIMER_BITS - 1 downto 0);
    signal half_baud_time    : std_logic;
    signal data_reg          : std_logic_vector(7 downto 0);
    signal wr_r              : std_logic;
    signal data_r            : std_logic_vector(7 downto 0);

    -- Quartus and Synplify Pro preservation / synchronizer attributes on 2-FF RX CDC chain (RST-24).
    attribute altera_attribute : string;
    attribute altera_attribute of q_uart : signal is
        "-name ADV_NETLIST_OPT_ALLOWED NEVER_ALLOW; -name SYNCHRONIZER_IDENTIFICATION FORCED; -name DONT_MERGE_REGISTER ON; -name PRESERVE_REGISTER ON";
    attribute altera_attribute of qq_uart : signal is
        "-name ADV_NETLIST_OPT_ALLOWED NEVER_ALLOW; -name DONT_MERGE_REGISTER ON; -name PRESERVE_REGISTER ON";

    attribute syn_preserve : boolean;
    attribute syn_preserve of q_uart  : signal is true;
    attribute syn_preserve of qq_uart : signal is true;

begin

    o_wr   <= wr_r;
    o_data <= data_r;

    -- Input synchronizer and edge history: async reset to idle '1' (RST-01, RST-09, RST-12, RST-13, RST-24)
    sync_proc : process (i_clk, rst_n)
    begin
        if rst_n = '0' then
            ck_uart <= '1';
            qq_uart <= '1';
            q_uart  <= '1';
        elsif rising_edge(i_clk) then
            ck_uart <= qq_uart;
            qq_uart <= q_uart;
            q_uart  <= i_uart_rx;
        end if;
    end process sync_proc;

    chg_proc : process (i_clk, rst_n)
    begin
        if rst_n = '0' then
            chg_counter <= C_CHG_MAX;
        elsif rising_edge(i_clk) then
            if qq_uart /= ck_uart then
                chg_counter <= (others => '0');
            elsif chg_counter /= C_CHG_MAX then
                chg_counter <= chg_counter + 1;
            end if;
        end if;
    end process chg_proc;

    half_baud_proc : process (i_clk, rst_n)
    begin
        if rst_n = '0' then
            half_baud_time <= '0';
        elsif rising_edge(i_clk) then
            if ck_uart = '0' and chg_counter >= (C_HALF_BAUD - 2) then
                half_baud_time <= '1';
            else
                half_baud_time <= '0';
            end if;
        end if;
    end process half_baud_proc;

    state_proc : process (i_clk, rst_n)
    begin
        if rst_n = '0' then
            state <= RXUL_IDLE;
        elsif rising_edge(i_clk) then
            if state = RXUL_IDLE then
                state <= RXUL_IDLE;
                if ck_uart = '0' and half_baud_time = '1' then
                    state <= RXUL_BIT_ZERO;
                end if;
            elsif state >= RXUL_WAIT and ck_uart = '1' then
                state <= RXUL_IDLE;
            elsif zero_baud_counter = '1' then
                if state <= RXUL_STOP then
                    state <= state + 1;
                end if;
            end if;
        end if;
    end process state_proc;

    -- Pure datapath: unreset clock-only processes (RST-11, RST-12)
    data_proc : process (i_clk)
    begin
        if rising_edge(i_clk) then
            if zero_baud_counter = '1' and state /= RXUL_STOP then
                data_reg <= qq_uart & data_reg(7 downto 1);
            end if;
        end if;
    end process data_proc;

    out_data_proc : process (i_clk)
    begin
        if rising_edge(i_clk) then
            if zero_baud_counter = '1' and state = RXUL_STOP and ck_uart = '1' then
                data_r <= data_reg;
            end if;
        end if;
    end process out_data_proc;

    -- Output strobe and baud control: async reset on rst_n = '0' (RST-01, RST-09, RST-12, RST-13)
    out_wr_proc : process (i_clk, rst_n)
    begin
        if rst_n = '0' then
            wr_r <= '0';
        elsif rising_edge(i_clk) then
            if zero_baud_counter = '1' and state = RXUL_STOP and ck_uart = '1' then
                wr_r <= '1';
            else
                wr_r <= '0';
            end if;
        end if;
    end process out_wr_proc;

    baud_proc : process (i_clk, rst_n)
    begin
        if rst_n = '0' then
            baud_counter <= (others => '0');
        elsif rising_edge(i_clk) then
            if state = RXUL_IDLE and ck_uart = '0' and half_baud_time = '1' then
                baud_counter <= C_CPB - 1;
            elsif state = RXUL_WAIT then
                baud_counter <= (others => '0');
            elsif zero_baud_counter = '1' and state < RXUL_STOP then
                baud_counter <= C_CPB - 1;
            elsif zero_baud_counter = '0' then
                baud_counter <= baud_counter - 1;
            end if;
        end if;
    end process baud_proc;

    zbaud_proc : process (i_clk, rst_n)
    begin
        if rst_n = '0' then
            zero_baud_counter <= '1';
        elsif rising_edge(i_clk) then
            if state = RXUL_IDLE and ck_uart = '0' and half_baud_time = '1' then
                zero_baud_counter <= '0';
            elsif state = RXUL_WAIT then
                zero_baud_counter <= '1';
            elsif zero_baud_counter = '1' and state < RXUL_STOP then
                zero_baud_counter <= '0';
            elsif baud_counter = 1 then
                zero_baud_counter <= '1';
            end if;
        end if;
    end process zbaud_proc;

end architecture rtl;
