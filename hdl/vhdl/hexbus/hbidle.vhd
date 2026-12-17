--------------------------------------------------------------------------------
-- Entity      : hbidle
-- Standard    : VHDL-93
-- Translated  : 1:1 from hdl/v2005/hexbus/hbidle.v (synchronous reset and
--               initial values kept for later V3 reset-refactor reference).
--
-- Original    : hbidle.v (ZipCPU dbgbus)
-- Purpose     : Inject periodic IDLE heartbeat words into the response stream
--               when the bus has been idle for 2^30 clocks.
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

entity hbidle is
    port (
        i_clk      : in  std_logic;
        i_reset    : in  std_logic;
        i_cmd_stb  : in  std_logic;
        i_cmd_word : in  std_logic_vector(33 downto 0);
        o_idl_busy : out std_logic;
        o_idl_stb  : out std_logic;
        o_idl_word : out std_logic_vector(33 downto 0);
        i_busy     : in  std_logic
    );
end entity hbidle;

architecture rtl of hbidle is

    constant IDLE_SUB_WORD : std_logic_vector(4 downto 0)  := "11011";
    constant C_ZERO_29     : std_logic_vector(28 downto 0) := (others => '0');
    constant IDLE_WORD     : std_logic_vector(33 downto 0) := IDLE_SUB_WORD & C_ZERO_29;

    signal idle_stb     : std_logic := '0';
    signal idle_counter : unsigned(29 downto 0) := (others => '0');
    signal idl_stb_r    : std_logic := '0';
    signal idl_word_r   : std_logic_vector(33 downto 0) := IDLE_WORD;
    signal idl_busy_w   : std_logic;

begin

    idl_busy_w <= idl_stb_r and i_busy;
    o_idl_busy <= idl_busy_w;
    o_idl_stb  <= idl_stb_r;
    o_idl_word <= idl_word_r;

    cnt_proc : process (i_clk)
        variable v_next_cnt : unsigned(30 downto 0);
    begin
        if rising_edge(i_clk) then
            if i_reset = '1' or i_cmd_stb = '1' then
                idle_stb     <= '0';
                idle_counter <= (others => '0');
            else
                v_next_cnt   := ('0' & idle_counter) + 1;
                idle_stb     <= v_next_cnt(30);
                idle_counter <= v_next_cnt(29 downto 0);
            end if;
        end if;
    end process cnt_proc;

    stb_proc : process (i_clk)
    begin
        if rising_edge(i_clk) then
            if i_reset = '1' then
                idl_stb_r <= '0';
            elsif i_cmd_stb = '1' and idl_busy_w = '0' then
                idl_stb_r <= '1';
            elsif idle_stb = '1' and idl_stb_r = '0' then
                idl_stb_r <= '1';
            elsif i_busy = '0' then
                idl_stb_r <= '0';
            end if;
        end if;
    end process stb_proc;

    word_proc : process (i_clk)
    begin
        if rising_edge(i_clk) then
            if i_cmd_stb = '1' and idl_busy_w = '0' then
                idl_word_r <= i_cmd_word;
            elsif i_busy = '0' then
                idl_word_r <= IDLE_WORD;
            end if;
        end if;
    end process word_proc;

end architecture rtl;
