--------------------------------------------------------------------------------
-- Entity      : hbdechex
-- Standard    : VHDL-93
-- Translated  : from hdl/v2005/hexbus/hbdechex.v. The 1:1 translation (proven
--               equal to the Verilog, tests/test_hexbus_vhdl.py) is
--               ref/hbdechex.vhd.
--               Any FORMAL sections of the Verilog original are not translated.
-- Reset       : docs/RESET_STANDARD.md (roadmap step 3.5), checked equal to
--               ref/ after reset (hdl/vhdl/hexbus/hexbus_reset_v3.py).
--               rst_n comes from the system reset bridge (RST-01, RST-21) and
--               is the asynchronous active-low reset of all control registers:
--                 r_dh_stb  : output strobe control, async reset to '0'
--                             (RST-07, RST-09, RST-12, RST-13).
--                 r_reset   : decoded 'T' soft-reset strobe, async reset to
--                             '0' (RST-07, RST-09, RST-12, RST-13; after >=2
--                             clocks of S_AXI_ARESETN = '0' in hexbus_axil_top,
--                             rx_stb = '0' clears r_reset to '0' before release).
--                 r_dh_bits : pure 5-bit datapath register, unreset in a
--                             separate clock-only process (RST-11, RST-12).
--               No := initial values on any signal (RST-07).
--
-- Original    : hbdechex.v (ZipCPU dbgbus)
-- Purpose     : Decode incoming hexadecimal ASCII bytes, together with out-of-band
--               command characters, into 5-bit tokens for hbpack.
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

entity hbdechex is
    port (
        i_clk     : in  std_logic;
        rst_n     : in  std_logic;
        i_stb     : in  std_logic;
        i_byte    : in  std_logic_vector(7 downto 0);
        o_dh_stb  : out std_logic;
        o_reset   : out std_logic;
        o_dh_bits : out std_logic_vector(4 downto 0)
    );
end entity hbdechex;

architecture rtl of hbdechex is

    signal r_dh_stb  : std_logic;
    signal r_reset   : std_logic;
    signal r_dh_bits : std_logic_vector(4 downto 0);

begin

    o_dh_stb  <= r_dh_stb;
    o_reset   <= r_reset;
    o_dh_bits <= r_dh_bits;

    -- Control registers: async reset on rst_n = '0' (RST-01, RST-09, RST-12, RST-13)
    ctrl_proc : process (i_clk, rst_n)
    begin
        if rst_n = '0' then
            r_dh_stb <= '0';
            r_reset  <= '0';
        elsif rising_edge(i_clk) then
            if i_stb = '1' and i_byte(6 downto 0) = "1010100" then
                r_reset <= '1';
            else
                r_reset <= '0';
            end if;

            if i_stb = '1' and i_byte(6 downto 0) /= "1111111" then
                r_dh_stb <= '1';
            else
                r_dh_stb <= '0';
            end if;
        end if;
    end process ctrl_proc;

    -- Pure datapath: unreset clock-only process (RST-11, RST-12)
    bits_proc : process (i_clk)
    begin
        if rising_edge(i_clk) then
            case i_byte(6 downto 0) is
                -- '0' .. '9'
                when "0110000" => r_dh_bits <= "00000";
                when "0110001" => r_dh_bits <= "00001";
                when "0110010" => r_dh_bits <= "00010";
                when "0110011" => r_dh_bits <= "00011";
                when "0110100" => r_dh_bits <= "00100";
                when "0110101" => r_dh_bits <= "00101";
                when "0110110" => r_dh_bits <= "00110";
                when "0110111" => r_dh_bits <= "00111";
                when "0111000" => r_dh_bits <= "01000";
                when "0111001" => r_dh_bits <= "01001";
                -- 'a' .. 'f'
                when "1100001" => r_dh_bits <= "01010";
                when "1100010" => r_dh_bits <= "01011";
                when "1100011" => r_dh_bits <= "01100";
                when "1100100" => r_dh_bits <= "01101";
                when "1100101" => r_dh_bits <= "01110";
                when "1100110" => r_dh_bits <= "01111";
                -- Out-of-band commands: 'R', 'W', 'A', 'S', 'T'
                when "1010010" => r_dh_bits <= "10000"; -- 5'h10 'R'
                when "1010111" => r_dh_bits <= "10001"; -- 5'h11 'W'
                when "1000001" => r_dh_bits <= "10010"; -- 5'h12 'A'
                when "1010011" => r_dh_bits <= "10011"; -- 5'h13 'S'
                when "1010100" => r_dh_bits <= "10110"; -- 5'h16 'T'
                when others    => r_dh_bits <= "11111"; -- 5'h1f end-of-word / ignore
            end case;
        end if;
    end process bits_proc;

end architecture rtl;
