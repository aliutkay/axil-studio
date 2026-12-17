--------------------------------------------------------------------------------
-- Entity      : hbnewline
-- Standard    : VHDL-93
-- Translated  : 1:1 from hdl/v2005/hexbus/hbnewline.v (synchronous reset and
--               initial values kept for later V3 reset-refactor reference).
--               The FORMAL section of the Verilog original is not translated.
--
-- Original    : hbnewline.v (ZipCPU dbgbus)
-- Purpose     : Append a carriage return / newline pair to the response stream
--               whenever the bus transitions from busy to idle.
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

entity hbnewline is
    port (
        i_clk     : in  std_logic;
        i_reset   : in  std_logic;
        i_stb     : in  std_logic;
        i_byte    : in  std_logic_vector(6 downto 0);
        o_nl_busy : out std_logic;
        o_nl_stb  : out std_logic;
        o_nl_byte : out std_logic_vector(6 downto 0);
        i_busy    : in  std_logic
    );
end entity hbnewline;

architecture rtl of hbnewline is

    constant C_CR   : std_logic_vector(6 downto 0) := "0001101"; -- 7'h0d
    constant C_LF   : std_logic_vector(6 downto 0) := "0001010"; -- 7'h0a
    constant C_IDLE : std_logic_vector(6 downto 0) := "1111111"; -- 7'h7f

    signal last_cr   : std_logic := '1';
    signal cr_state  : std_logic := '0';
    signal nl_stb_r  : std_logic := '0';
    signal loaded    : std_logic := '0';
    signal nl_byte_r : std_logic_vector(6 downto 0) := C_IDLE;
    signal nl_busy_w : std_logic;

begin

    nl_busy_w <= (i_busy and nl_stb_r and loaded) or (cr_state and (not i_busy));
    o_nl_busy <= nl_busy_w;
    o_nl_stb  <= nl_stb_r;
    o_nl_byte <= nl_byte_r;

    nl_proc : process (i_clk)
    begin
        if rising_edge(i_clk) then
            if i_reset = '1' then
                cr_state  <= '0';
                last_cr   <= '1';
                nl_stb_r  <= '0';
                loaded    <= '0';
                nl_byte_r <= C_IDLE;
            elsif i_stb = '1' and nl_busy_w = '0' then
                nl_stb_r  <= i_stb;
                nl_byte_r <= i_byte;
                if i_byte = C_CR then
                    cr_state <= '1';
                    last_cr  <= '1';
                else
                    cr_state <= '0';
                    last_cr  <= '0';
                end if;
                loaded <= '1';
            elsif i_busy = '0' then
                if last_cr = '0' then
                    cr_state  <= '1';
                    nl_byte_r <= C_CR;
                    last_cr   <= not i_stb;
                    nl_stb_r  <= not i_stb;
                    loaded    <= '0';
                elsif cr_state = '1' then
                    cr_state  <= '0';
                    nl_byte_r <= C_LF;
                    nl_stb_r  <= '1';
                    loaded    <= '1';
                else
                    loaded    <= '0';
                    nl_stb_r  <= '0';
                    nl_byte_r <= C_IDLE;
                end if;
            end if;
        end if;
    end process nl_proc;

end architecture rtl;
