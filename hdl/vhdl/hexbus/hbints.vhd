--------------------------------------------------------------------------------
-- Entity      : hbints
-- Standard    : VHDL-93
-- Translated  : from hdl/v2005/hexbus/hbints.v. The 1:1 translation (proven
--               equal to the Verilog, tests/test_hexbus_vhdl.py) is
--               ref/hbints.vhd.
--               The FORMAL section of the Verilog original is not translated.
-- Reset       : docs/RESET_STANDARD.md (roadmap step 3.5), checked equal to
--               ref/ after reset (hdl/vhdl/hexbus/hexbus_reset_v3.py).
--               rst_n comes from the system reset bridge (RST-01, RST-21);
--               i_reset is the synchronous protocol soft reset from hexbus 'T'
--               (RST-14):
--                 int_state, pending_interrupt, loaded, int_stb_r : control
--                             registers, async reset to '0' on rst_n = '0' and
--                             sync cleared on i_reset = '1' (RST-09, RST-12,
--                             RST-13, RST-14).
--                 int_loaded : control flag tracking whether INT_WORD is
--                             loaded, async reset to '1' on rst_n = '0'
--                             (init-only in 1:1, not reset by soft i_reset;
--                             RST-07, RST-08, RST-09, RST-12, RST-13).
--                 int_word_r : pure 34-bit output datapath (written on every
--                             cycle that activates int_stb_r), unreset in a
--                             separate clock-only process (RST-11, RST-12).
--               No := initial values on any signal (RST-07).
--
-- Original    : hbints.v (ZipCPU dbgbus)
-- Purpose     : Inject interrupt notification words into the response stream
--               when idle and act as a single-stage response buffer.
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

entity hbints is
    port (
        i_clk       : in  std_logic;
        rst_n       : in  std_logic;
        i_reset     : in  std_logic;
        i_interrupt : in  std_logic;
        i_stb       : in  std_logic;
        i_word      : in  std_logic_vector(33 downto 0);
        o_int_busy  : out std_logic;
        o_int_stb   : out std_logic;
        o_int_word  : out std_logic_vector(33 downto 0);
        i_busy      : in  std_logic
    );
end entity hbints;

architecture rtl of hbints is

    constant INT_PREFIX : std_logic_vector(4 downto 0)  := "11010";
    constant C_ZERO_29  : std_logic_vector(28 downto 0) := (others => '0');
    constant INT_WORD   : std_logic_vector(33 downto 0) := INT_PREFIX & C_ZERO_29;

    signal int_state         : std_logic;
    signal pending_interrupt : std_logic;
    signal loaded            : std_logic;
    signal int_stb_r         : std_logic;
    signal int_loaded        : std_logic;
    signal int_word_r        : std_logic_vector(33 downto 0);
    signal int_busy_w        : std_logic;

begin

    int_busy_w <= int_stb_r and loaded;
    o_int_busy <= int_busy_w;
    o_int_stb  <= int_stb_r;
    o_int_word <= int_word_r;

    -- Control registers: async reset on rst_n = '0', sync soft reset on i_reset (RST-01, RST-09, RST-12, RST-13, RST-14)
    int_state_proc : process (i_clk, rst_n)
    begin
        if rst_n = '0' then
            int_state <= '0';
        elsif rising_edge(i_clk) then
            if i_reset = '1' then
                int_state <= '0';
            elsif i_interrupt = '1' and int_state = '0' then
                int_state <= '1';
            elsif pending_interrupt = '0' and i_interrupt = '0' then
                int_state <= '0';
            end if;
        end if;
    end process int_state_proc;

    pending_int_proc : process (i_clk, rst_n)
    begin
        if rst_n = '0' then
            pending_interrupt <= '0';
        elsif rising_edge(i_clk) then
            if i_reset = '1' then
                pending_interrupt <= '0';
            elsif i_interrupt = '1' and int_state = '0' then
                pending_interrupt <= '1';
            elsif int_stb_r = '1' and i_busy = '0' and int_loaded = '1' then
                pending_interrupt <= '0';
            end if;
        end if;
    end process pending_int_proc;

    loaded_proc : process (i_clk, rst_n)
    begin
        if rst_n = '0' then
            loaded <= '0';
        elsif rising_edge(i_clk) then
            if i_reset = '1' then
                loaded <= '0';
            elsif i_stb = '1' and int_busy_w = '0' then
                loaded <= '1';
            elsif int_stb_r = '1' and i_busy = '0' then
                loaded <= '0';
            end if;
        end if;
    end process loaded_proc;

    int_stb_proc : process (i_clk, rst_n)
    begin
        if rst_n = '0' then
            int_stb_r <= '0';
        elsif rising_edge(i_clk) then
            if i_reset = '1' then
                int_stb_r <= '0';
            elsif i_stb = '1' and int_busy_w = '0' then
                int_stb_r <= '1';
            elsif pending_interrupt = '1' and (int_loaded = '0' or i_busy = '1') then
                int_stb_r <= '1';
            elsif loaded = '0' or i_busy = '0' then
                int_stb_r <= '0';
            end if;
        end if;
    end process int_stb_proc;

    -- int_loaded flag: async reset to '1' on rst_n = '0' (init-only in 1:1, RST-07, RST-08, RST-09, RST-12, RST-13)
    int_loaded_proc : process (i_clk, rst_n)
    begin
        if rst_n = '0' then
            int_loaded <= '1';
        elsif rising_edge(i_clk) then
            if i_stb = '1' and int_busy_w = '0' then
                int_loaded <= '0';
            elsif i_busy = '0' or int_stb_r = '0' then
                int_loaded <= '1';
            end if;
        end if;
    end process int_loaded_proc;

    -- Pure datapath: unreset clock-only process (RST-11, RST-12)
    word_proc : process (i_clk)
    begin
        if rising_edge(i_clk) then
            if i_stb = '1' and int_busy_w = '0' then
                int_word_r <= i_word;
            elsif i_busy = '0' or int_stb_r = '0' then
                int_word_r <= INT_WORD;
            end if;
        end if;
    end process word_proc;

end architecture rtl;
