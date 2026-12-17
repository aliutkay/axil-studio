--------------------------------------------------------------------------------
-- Entity      : hbpack
-- Standard    : VHDL-93
-- Translated  : from hdl/v2005/hexbus/hbpack.v. The 1:1 translation (proven
--               equal to the Verilog, tests/test_hexbus_vhdl.py) is
--               ref/hbpack.vhd.
--               The FORMAL section of the Verilog original is not translated.
-- Reset       : docs/RESET_STANDARD.md (roadmap step 3.5), checked equal to
--               ref/ after reset (hdl/vhdl/hexbus/hexbus_reset_v3.py).
--               rst_n comes from the system reset bridge (RST-01, RST-21);
--               i_reset is the synchronous protocol soft reset from hexbus 'T'
--               (RST-14):
--                 cmd_loaded : control state, async reset to '0' on rst_n = '0'
--                              and sync cleared on i_reset = '1' (RST-09, RST-14).
--                 pck_stb_r  : output valid strobe, async reset to '0' and
--                              suppressed synchronously on i_reset = '1' (RST-09,
--                              RST-14).
--                 r_word     : pure 34-bit datapath accumulator (overwritten
--                              on command header when cmd_loaded goes '1'),
--                              unreset clock-only process (RST-11, RST-12).
--                 pck_word_r : pure 34-bit output datapath (loaded whenever
--                              pck_stb_r rises), unreset clock-only process
--                              (RST-11, RST-12).
--               No := initial values on any signal (RST-07).
--
-- Original    : hbpack.v (ZipCPU dbgbus)
-- Purpose     : Pack incoming 5-bit decoded nibbles and out-of-band command
--               indicators into 34-bit command words.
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

entity hbpack is
    port (
        i_clk      : in  std_logic;
        rst_n      : in  std_logic;
        i_reset    : in  std_logic;
        i_stb      : in  std_logic;
        i_bits     : in  std_logic_vector(4 downto 0);
        o_pck_stb  : out std_logic;
        o_pck_word : out std_logic_vector(33 downto 0)
    );
end entity hbpack;

architecture rtl of hbpack is

    signal cmd_loaded : std_logic;
    signal r_word     : std_logic_vector(33 downto 0);
    signal pck_stb_r  : std_logic;
    signal pck_word_r : std_logic_vector(33 downto 0);

begin

    o_pck_stb  <= pck_stb_r;
    o_pck_word <= pck_word_r;

    -- Control registers: async reset on rst_n = '0', sync soft reset on i_reset (RST-01, RST-09, RST-13, RST-14)
    cmd_loaded_proc : process (i_clk, rst_n)
    begin
        if rst_n = '0' then
            cmd_loaded <= '0';
        elsif rising_edge(i_clk) then
            if i_reset = '1' then
                cmd_loaded <= '0';
            elsif i_stb = '1' and i_bits(4 downto 2) = "100" then
                cmd_loaded <= '1';
            elsif i_stb = '1' and i_bits(4) = '1' then
                cmd_loaded <= '0';
            end if;
        end if;
    end process cmd_loaded_proc;

    pck_stb_proc : process (i_clk, rst_n)
    begin
        if rst_n = '0' then
            pck_stb_r <= '0';
        elsif rising_edge(i_clk) then
            if i_reset = '0' and i_stb = '1' and cmd_loaded = '1' and i_bits(4) = '1' then
                pck_stb_r <= '1';
            else
                pck_stb_r <= '0';
            end if;
        end if;
    end process pck_stb_proc;

    -- Pure datapath: unreset clock-only processes (RST-11, RST-12)
    r_word_proc : process (i_clk)
    begin
        if rising_edge(i_clk) then
            if i_stb = '1' then
                if i_bits(4) = '1' then
                    r_word(33 downto 32) <= i_bits(1 downto 0);
                    r_word(31 downto 0)  <= (others => '0');
                else
                    r_word(31 downto 0) <= r_word(27 downto 0) & i_bits(3 downto 0);
                end if;
            end if;
        end if;
    end process r_word_proc;

    pck_word_proc : process (i_clk)
    begin
        if rising_edge(i_clk) then
            if i_stb = '1' then
                pck_word_r <= r_word;
            end if;
        end if;
    end process pck_word_proc;

end architecture rtl;
