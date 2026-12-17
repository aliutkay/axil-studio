--------------------------------------------------------------------------------
-- Entity      : rxuartlite
-- Standard    : VHDL-93
-- Translated  : 1:1 from hdl/v2005/wbuart32/rxuartlite.v (synchronous reset and
--               initial values kept for later V3 reset-refactor reference).
--               The FORMAL section of the Verilog original is not translated.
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
        i_reset   : in  std_logic;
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

    signal state             : unsigned(3 downto 0) := RXUL_IDLE;
    signal baud_counter      : unsigned(TIMER_BITS - 1 downto 0) := (others => '0');
    signal zero_baud_counter : std_logic := '1';
    signal q_uart            : std_logic := '1';
    signal qq_uart           : std_logic := '1';
    signal ck_uart           : std_logic := '1';
    signal chg_counter       : unsigned(TIMER_BITS - 1 downto 0) := (others => '1');
    signal half_baud_time    : std_logic := '0';
    signal data_reg          : std_logic_vector(7 downto 0);
    signal wr_r              : std_logic := '0';
    signal data_r            : std_logic_vector(7 downto 0) := (others => '0');

begin

    o_wr   <= wr_r;
    o_data <= data_r;

    sync_proc : process (i_clk)
    begin
        if rising_edge(i_clk) then
            if i_reset = '1' then
                ck_uart <= '1';
                qq_uart <= '1';
                q_uart  <= '1';
            else
                ck_uart <= qq_uart;
                qq_uart <= q_uart;
                q_uart  <= i_uart_rx;
            end if;
        end if;
    end process sync_proc;

    chg_proc : process (i_clk)
    begin
        if rising_edge(i_clk) then
            if i_reset = '1' then
                chg_counter <= C_CHG_MAX;
            elsif qq_uart /= ck_uart then
                chg_counter <= (others => '0');
            elsif chg_counter /= C_CHG_MAX then
                chg_counter <= chg_counter + 1;
            end if;
        end if;
    end process chg_proc;

    half_baud_proc : process (i_clk)
    begin
        if rising_edge(i_clk) then
            if i_reset = '1' then
                half_baud_time <= '0';
            elsif ck_uart = '0' and chg_counter >= (C_HALF_BAUD - 2) then
                half_baud_time <= '1';
            else
                half_baud_time <= '0';
            end if;
        end if;
    end process half_baud_proc;

    state_proc : process (i_clk)
    begin
        if rising_edge(i_clk) then
            if i_reset = '1' then
                state <= RXUL_IDLE;
            elsif state = RXUL_IDLE then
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

    data_proc : process (i_clk)
    begin
        if rising_edge(i_clk) then
            if zero_baud_counter = '1' and state /= RXUL_STOP then
                data_reg <= qq_uart & data_reg(7 downto 1);
            end if;
        end if;
    end process data_proc;

    out_proc : process (i_clk)
    begin
        if rising_edge(i_clk) then
            if i_reset = '1' then
                wr_r   <= '0';
                data_r <= (others => '0');
            elsif zero_baud_counter = '1' and state = RXUL_STOP and ck_uart = '1' then
                wr_r   <= '1';
                data_r <= data_reg;
            else
                wr_r <= '0';
            end if;
        end if;
    end process out_proc;

    baud_proc : process (i_clk)
    begin
        if rising_edge(i_clk) then
            if i_reset = '1' then
                baud_counter <= (others => '0');
            elsif state = RXUL_IDLE and ck_uart = '0' and half_baud_time = '1' then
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

    zbaud_proc : process (i_clk)
    begin
        if rising_edge(i_clk) then
            if i_reset = '1' then
                zero_baud_counter <= '1';
            elsif state = RXUL_IDLE and ck_uart = '0' and half_baud_time = '1' then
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
