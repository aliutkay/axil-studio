--------------------------------------------------------------------------------
-- Entity      : txuartlite
-- Standard    : VHDL-93
-- Translated  : 1:1 from hdl/v2005/wbuart32/txuartlite.v (synchronous reset and
--               initial values kept for later V3 reset-refactor reference).
--               FORMAL and VERIFIC_SVA sections of the Verilog original are
--               not translated.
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
        i_reset   : in  std_logic;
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

    signal baud_counter      : unsigned(TIMING_BITS - 1 downto 0) := (others => '0');
    signal state             : unsigned(3 downto 0) := TXUL_IDLE;
    signal lcl_data          : std_logic_vector(7 downto 0) := x"FF";
    signal r_busy            : std_logic := '1';
    signal zero_baud_counter : std_logic := '1';
    signal uart_tx_r         : std_logic := '1';

begin

    o_busy    <= r_busy;
    o_uart_tx <= uart_tx_r;

    fsm_proc : process (i_clk)
    begin
        if rising_edge(i_clk) then
            if i_reset = '1' then
                r_busy <= '1';
                state  <= TXUL_IDLE;
            elsif zero_baud_counter = '0' then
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

    data_proc : process (i_clk)
    begin
        if rising_edge(i_clk) then
            if i_reset = '1' then
                lcl_data <= x"FF";
            elsif i_wr = '1' and r_busy = '0' then
                lcl_data <= i_data;
            elsif zero_baud_counter = '1' then
                lcl_data <= '1' & lcl_data(7 downto 1);
            end if;
        end if;
    end process data_proc;

    tx_proc : process (i_clk)
    begin
        if rising_edge(i_clk) then
            if i_reset = '1' then
                uart_tx_r <= '1';
            elsif i_wr = '1' and r_busy = '0' then
                uart_tx_r <= '0';
            elsif zero_baud_counter = '1' then
                uart_tx_r <= lcl_data(0);
            end if;
        end if;
    end process tx_proc;

    baud_proc : process (i_clk)
    begin
        if rising_edge(i_clk) then
            if i_reset = '1' then
                zero_baud_counter <= '1';
                baud_counter      <= (others => '0');
            else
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
        end if;
    end process baud_proc;

end architecture rtl;
