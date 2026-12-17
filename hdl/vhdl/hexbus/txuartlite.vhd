--------------------------------------------------------------------------------
-- Entity      : txuartlite
-- Standard    : VHDL-93
-- Translated  : from hdl/v2005/wbuart32/txuartlite.v. The 1:1 translation
--               (proven equal to the Verilog, tests/test_hexbus_vhdl.py) is
--               ref/txuartlite.vhd.
--               FORMAL and VERIFIC_SVA sections of the Verilog original are
--               not translated.
-- Reset       : docs/RESET_STANDARD.md (roadmap step 3.5), checked equal to
--               ref/ after reset (hdl/vhdl/hexbus/hexbus_reset_v3.py).
--               rst_n replaces the synchronous i_reset of the 1:1 version
--               (driven directly by S_AXI_ARESETN in hexbus_axil_top, RST-01,
--               RST-21):
--                 r_busy, state, baud_counter, zero_baud_counter : FSM and
--                             baud control registers, async reset to '1',
--                             TXUL_IDLE, 0, '1' (RST-08, RST-09, RST-12,
--                             RST-13).
--                 uart_tx_r : drives external TX pin o_uart_tx, async reset to
--                             idle '1' (RST-09, RST-19).
--                 lcl_data  : shift register feeding uart_tx_r directly on
--                             every idle clock when zero_baud_counter = '1';
--                             MUST async reset to x"FF" so idle TX stays '1'
--                             after reset (RST-08, RST-09, RST-19).
--               No := initial values on any signal (RST-07).
--
-- Original    : txuartlite.v (ZipCPU wbuart32)
-- Purpose     : Transmit 8N1 bytes over a single UART TX line.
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

entity txuartlite is
    generic (
        TIMING_BITS     : integer range 3 to 24 := 24;
        CLOCKS_PER_BAUD : integer range 4 to 16777215 := 8
    );
    port (
        i_clk     : in  std_logic;
        rst_n     : in  std_logic;
        i_wr      : in  std_logic;
        i_data    : in  std_logic_vector(7 downto 0);
        o_uart_tx : out std_logic;
        o_busy    : out std_logic
    );
end entity txuartlite;

architecture rtl of txuartlite is

    constant TXUL_BIT_ZERO : unsigned(3 downto 0) := x"0";
    constant TXUL_STOP     : unsigned(3 downto 0) := x"8";
    constant TXUL_IDLE     : unsigned(3 downto 0) := x"F";

    constant C_CPB : unsigned(TIMING_BITS - 1 downto 0) :=
        to_unsigned(CLOCKS_PER_BAUD, TIMING_BITS);

    signal baud_counter      : unsigned(TIMING_BITS - 1 downto 0);
    signal state             : unsigned(3 downto 0);
    signal lcl_data          : std_logic_vector(7 downto 0);
    signal r_busy            : std_logic;
    signal zero_baud_counter : std_logic;
    signal uart_tx_r         : std_logic;

begin

    o_busy    <= r_busy;
    o_uart_tx <= uart_tx_r;

    -- Control FSM: async reset on rst_n = '0' (RST-01, RST-09, RST-12, RST-13)
    fsm_proc : process (i_clk, rst_n)
    begin
        if rst_n = '0' then
            r_busy <= '1';
            state  <= TXUL_IDLE;
        elsif rising_edge(i_clk) then
            if zero_baud_counter = '0' then
                r_busy <= '1';
            elsif state > TXUL_STOP then
                state  <= TXUL_IDLE;
                r_busy <= '0';
                if i_wr = '1' and r_busy = '0' then
                    r_busy <= '1';
                    state  <= TXUL_BIT_ZERO;
                end if;
            else
                r_busy <= '1';
                if state <= TXUL_STOP then
                    state <= state + 1;
                else
                    state <= TXUL_IDLE;
                end if;
            end if;
        end if;
    end process fsm_proc;

    -- Shift register feeds uart_tx_r in idle; async reset to x"FF" (RST-08, RST-09, RST-19)
    data_proc : process (i_clk, rst_n)
    begin
        if rst_n = '0' then
            lcl_data <= x"FF";
        elsif rising_edge(i_clk) then
            if i_wr = '1' and r_busy = '0' then
                lcl_data <= i_data;
            elsif zero_baud_counter = '1' then
                lcl_data <= '1' & lcl_data(7 downto 1);
            end if;
        end if;
    end process data_proc;

    -- Pin-driving TX register: async reset to idle '1' (RST-01, RST-09, RST-19)
    tx_proc : process (i_clk, rst_n)
    begin
        if rst_n = '0' then
            uart_tx_r <= '1';
        elsif rising_edge(i_clk) then
            if i_wr = '1' and r_busy = '0' then
                uart_tx_r <= '0';
            elsif zero_baud_counter = '1' then
                uart_tx_r <= lcl_data(0);
            end if;
        end if;
    end process tx_proc;

    -- Baud counter control: async reset on rst_n = '0' (RST-01, RST-09, RST-12, RST-13)
    baud_proc : process (i_clk, rst_n)
    begin
        if rst_n = '0' then
            zero_baud_counter <= '1';
            baud_counter      <= (others => '0');
        elsif rising_edge(i_clk) then
            if baud_counter = 1 then
                zero_baud_counter <= '1';
            else
                zero_baud_counter <= '0';
            end if;

            if state = TXUL_IDLE then
                baud_counter      <= (others => '0');
                zero_baud_counter <= '1';
                if i_wr = '1' and r_busy = '0' then
                    baud_counter      <= C_CPB - 1;
                    zero_baud_counter <= '0';
                end if;
            elsif zero_baud_counter = '0' then
                baud_counter <= baud_counter - 1;
            elsif state > TXUL_STOP then
                baud_counter      <= (others => '0');
                zero_baud_counter <= '1';
            elsif state = TXUL_STOP then
                baud_counter <= C_CPB - 2;
            else
                baud_counter <= C_CPB - 1;
            end if;
        end if;
    end process baud_proc;

end architecture rtl;
