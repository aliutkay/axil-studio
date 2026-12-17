--------------------------------------------------------------------------------
-- Entity      : hbgenhex
-- Standard    : VHDL-93
-- Translated  : from hdl/v2005/hexbus/hbgenhex.v. The 1:1 translation (proven
--               equal to the Verilog, tests/test_hexbus_vhdl.py) is
--               ref/hbgenhex.vhd.
--               The FORMAL section of the Verilog original is not translated.
-- Reset       : docs/RESET_STANDARD.md (roadmap step 3.5), checked equal to
--               ref/ after reset (hdl/vhdl/hexbus/hexbus_reset_v3.py).
--               rst_n comes from the system reset bridge (RST-01, RST-21);
--               i_reset is the synchronous protocol soft reset from hexbus 'T'
--               (RST-14):
--                 gx_stb_r  : output valid strobe, async reset to '0' on
--                             rst_n = '0' and sync cleared on i_reset = '1'
--                             (RST-09, RST-12, RST-13, RST-14).
--                 gx_char_r : pure 7-bit output datapath (loaded whenever
--                             gx_busy_w = '0'), unreset clock-only process
--                             (RST-11, RST-12).
--               No := initial values on any signal (RST-07).
--
-- Original    : hbgenhex.v (ZipCPU dbgbus)
-- Purpose     : Convert 5-bit response tokens into printable 7-bit ASCII
--               characters (or 0x0D carriage return for unknown codes).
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

entity hbgenhex is
    port (
        i_clk     : in  std_logic;
        rst_n     : in  std_logic;
        i_reset   : in  std_logic;
        i_stb     : in  std_logic;
        i_bits    : in  std_logic_vector(4 downto 0);
        o_gx_busy : out std_logic;
        o_gx_stb  : out std_logic;
        o_gx_char : out std_logic_vector(6 downto 0);
        i_busy    : in  std_logic
    );
end entity hbgenhex;

architecture rtl of hbgenhex is

    signal w_gx_char : std_logic_vector(6 downto 0);
    signal gx_stb_r  : std_logic;
    signal gx_char_r : std_logic_vector(6 downto 0);
    signal gx_busy_w : std_logic;

begin

    gx_busy_w <= gx_stb_r and i_busy;
    o_gx_busy <= gx_busy_w;
    o_gx_stb  <= gx_stb_r;
    o_gx_char <= gx_char_r;

    -- Control register: async reset on rst_n = '0', sync soft reset on i_reset (RST-01, RST-09, RST-12, RST-13, RST-14)
    stb_proc : process (i_clk, rst_n)
    begin
        if rst_n = '0' then
            gx_stb_r <= '0';
        elsif rising_edge(i_clk) then
            if i_reset = '1' then
                gx_stb_r <= '0';
            elsif gx_busy_w = '0' then
                gx_stb_r <= i_stb;
            end if;
        end if;
    end process stb_proc;

    lut_proc : process (i_bits)
    begin
        case i_bits is
            when "00000" => w_gx_char <= "0110000"; -- '0' (0x30)
            when "00001" => w_gx_char <= "0110001"; -- '1' (0x31)
            when "00010" => w_gx_char <= "0110010"; -- '2' (0x32)
            when "00011" => w_gx_char <= "0110011"; -- '3' (0x33)
            when "00100" => w_gx_char <= "0110100"; -- '4' (0x34)
            when "00101" => w_gx_char <= "0110101"; -- '5' (0x35)
            when "00110" => w_gx_char <= "0110110"; -- '6' (0x36)
            when "00111" => w_gx_char <= "0110111"; -- '7' (0x37)
            when "01000" => w_gx_char <= "0111000"; -- '8' (0x38)
            when "01001" => w_gx_char <= "0111001"; -- '9' (0x39)
            when "01010" => w_gx_char <= "1100001"; -- 'a' (0x61)
            when "01011" => w_gx_char <= "1100010"; -- 'b' (0x62)
            when "01100" => w_gx_char <= "1100011"; -- 'c' (0x63)
            when "01101" => w_gx_char <= "1100100"; -- 'd' (0x64)
            when "01110" => w_gx_char <= "1100101"; -- 'e' (0x65)
            when "01111" => w_gx_char <= "1100110"; -- 'f' (0x66)
            when "10000" => w_gx_char <= "1010010"; -- 'R' (0x52)
            when "10001" => w_gx_char <= "1001011"; -- 'K' (0x4B)
            when "10010" => w_gx_char <= "1000001"; -- 'A' (0x41)
            when "10011" => w_gx_char <= "1010011"; -- 'S' (0x53)
            when "11000" => w_gx_char <= "1010100"; -- 'T' (0x54)
            when "11001" => w_gx_char <= "1000101"; -- 'E' (0x45)
            when "11010" => w_gx_char <= "1001001"; -- 'I' (0x49)
            when "11011" => w_gx_char <= "1011010"; -- 'Z' (0x5A)
            when others  => w_gx_char <= "0001101"; -- CR  (0x0D)
        end case;
    end process lut_proc;

    -- Pure datapath: unreset clock-only process (RST-11, RST-12)
    char_proc : process (i_clk)
    begin
        if rising_edge(i_clk) then
            if gx_busy_w = '0' then
                gx_char_r <= w_gx_char;
            end if;
        end if;
    end process char_proc;

end architecture rtl;
