--------------------------------------------------------------------------------
-- Entity      : hbdeword
-- Standard    : VHDL-93
-- Translated  : 1:1 from hdl/v2005/hexbus/hbdeword.v (synchronous reset and
--               initial values kept for later V3 reset-refactor reference).
--               The FORMAL section of the Verilog original is not translated.
--
-- Original    : hbdeword.v (ZipCPU dbgbus)
-- Purpose     : Disassemble 34-bit response words into a sequence of 5-bit
--               tokens (command prefix followed by 8 hex nibbles, or single
--               5-bit special token).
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

entity hbdeword is
    port (
        i_clk     : in  std_logic;
        i_reset   : in  std_logic;
        i_stb     : in  std_logic;
        i_word    : in  std_logic_vector(33 downto 0);
        o_dw_busy : out std_logic;
        o_dw_stb  : out std_logic;
        o_dw_bits : out std_logic_vector(4 downto 0);
        i_tx_busy : in  std_logic
    );
end entity hbdeword;

architecture rtl of hbdeword is

    signal r_len     : unsigned(3 downto 0) := (others => '0');
    signal r_word    : std_logic_vector(31 downto 0);
    signal dw_stb_r  : std_logic := '0';
    signal dw_bits_r : std_logic_vector(4 downto 0);
    signal dw_busy_w : std_logic;

begin

    dw_busy_w <= dw_stb_r;
    o_dw_busy <= dw_busy_w;
    o_dw_stb  <= dw_stb_r;
    o_dw_bits <= dw_bits_r;

    ctrl_proc : process (i_clk)
    begin
        if rising_edge(i_clk) then
            if i_reset = '1' then
                r_len    <= (others => '0');
                dw_stb_r <= '0';
            elsif i_stb = '1' and dw_busy_w = '0' then
                dw_stb_r <= '1';
                if i_word(33 downto 32) = "11" then
                    r_len <= x"0";
                else
                    r_len <= x"8";
                end if;
            elsif i_tx_busy = '0' then
                if r_len /= x"0" then
                    dw_stb_r <= '1';
                    r_len    <= r_len - 1;
                else
                    dw_stb_r <= '0';
                end if;
            end if;
        end if;
    end process ctrl_proc;

    word_proc : process (i_clk)
    begin
        if rising_edge(i_clk) then
            if i_stb = '1' and dw_busy_w = '0' then
                r_word <= i_word(31 downto 0);
            elsif i_tx_busy = '0' then
                r_word <= r_word(27 downto 0) & "0000";
            end if;
        end if;
    end process word_proc;

    bits_proc : process (i_clk)
    begin
        if rising_edge(i_clk) then
            if i_stb = '1' and dw_busy_w = '0' then
                if i_word(33 downto 32) = "11" then
                    dw_bits_r <= i_word(33 downto 29);
                else
                    dw_bits_r <= "100" & i_word(33 downto 32);
                end if;
            elsif i_tx_busy = '0' then
                dw_bits_r <= '0' & r_word(31 downto 28);
            end if;
        end if;
    end process bits_proc;

end architecture rtl;
