--------------------------------------------------------------------------------
-- Entity      : hbdeword
-- Standard    : VHDL-93
-- Translated  : from hdl/v2005/hexbus/hbdeword.v. The 1:1 translation (proven
--               equal to the Verilog, tests/test_hexbus_vhdl.py) is
--               ref/hbdeword.vhd.
--               The FORMAL section of the Verilog original is not translated.
-- Reset       : docs/RESET_STANDARD.md (roadmap step 3.5), checked equal to
--               ref/ after reset (hdl/vhdl/hexbus/hexbus_reset_v3.py).
--               rst_n comes from the system reset bridge (RST-01, RST-21);
--               i_reset is the synchronous protocol soft reset from hexbus 'T'
--               (RST-14):
--                 r_len     : nibble counter, async reset to 0 on rst_n = '0'
--                             and sync cleared on i_reset = '1' (RST-09, RST-14).
--                 dw_stb_r  : output valid strobe (also drives o_dw_busy),
--                             async reset to '0' and sync cleared on i_reset = '1'
--                             (RST-09, RST-14).
--                 r_word    : pure 32-bit shift datapath (loaded on accept),
--                             unreset clock-only process (RST-11, RST-12).
--                 dw_bits_r : pure 5-bit output datapath (loaded whenever
--                             dw_stb_r rises), unreset clock-only process
--                             (RST-11, RST-12).
--               No := initial values on any signal (RST-07).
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
        rst_n     : in  std_logic;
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

    signal r_len     : unsigned(3 downto 0);
    signal r_word    : std_logic_vector(31 downto 0);
    signal dw_stb_r  : std_logic;
    signal dw_bits_r : std_logic_vector(4 downto 0);
    signal dw_busy_w : std_logic;

begin

    dw_busy_w <= dw_stb_r;
    o_dw_busy <= dw_busy_w;
    o_dw_stb  <= dw_stb_r;
    o_dw_bits <= dw_bits_r;

    -- Control registers: async reset on rst_n = '0', sync soft reset on i_reset (RST-01, RST-09, RST-12, RST-13, RST-14)
    ctrl_proc : process (i_clk, rst_n)
    begin
        if rst_n = '0' then
            r_len    <= (others => '0');
            dw_stb_r <= '0';
        elsif rising_edge(i_clk) then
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

    -- Pure datapath: unreset clock-only processes (RST-11, RST-12)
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
