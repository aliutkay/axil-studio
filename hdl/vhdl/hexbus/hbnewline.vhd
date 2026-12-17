--------------------------------------------------------------------------------
-- Entity      : hbnewline
-- Standard    : VHDL-93
-- Translated  : from hdl/v2005/hexbus/hbnewline.v. The 1:1 translation (proven
--               equal to the Verilog, tests/test_hexbus_vhdl.py) is
--               ref/hbnewline.vhd.
--               The FORMAL section of the Verilog original is not translated.
-- Reset       : docs/RESET_STANDARD.md (roadmap step 3.5), checked equal to
--               ref/ after reset (hdl/vhdl/hexbus/hexbus_reset_v3.py).
--               rst_n comes from the system reset bridge (RST-01, RST-21);
--               i_reset is the synchronous protocol soft reset from hexbus 'T'
--               (RST-14):
--                 cr_state, last_cr, nl_stb_r, loaded : FSM and output valid
--                             control registers, async reset on rst_n = '0'
--                             ('0', '1', '0', '0') and sync reset to the same
--                             constants on i_reset = '1' (RST-08, RST-09,
--                             RST-12, RST-13, RST-14).
--                 nl_byte_r : pure 7-bit output datapath (written on every
--                             cycle that asserts nl_stb_r), unreset in a
--                             separate clock-only process (RST-11, RST-12).
--               No := initial values on any signal (RST-07).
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
        rst_n     : in  std_logic;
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

    signal last_cr   : std_logic;
    signal cr_state  : std_logic;
    signal nl_stb_r  : std_logic;
    signal loaded    : std_logic;
    signal nl_byte_r : std_logic_vector(6 downto 0);
    signal nl_busy_w : std_logic;

begin

    nl_busy_w <= (i_busy and nl_stb_r and loaded) or (cr_state and (not i_busy));
    o_nl_busy <= nl_busy_w;
    o_nl_stb  <= nl_stb_r;
    o_nl_byte <= nl_byte_r;

    -- Control FSM: async reset on rst_n = '0', sync soft reset on i_reset (RST-01, RST-08, RST-09, RST-12, RST-13, RST-14)
    ctrl_proc : process (i_clk, rst_n)
    begin
        if rst_n = '0' then
            cr_state <= '0';
            last_cr  <= '1';
            nl_stb_r <= '0';
            loaded   <= '0';
        elsif rising_edge(i_clk) then
            if i_reset = '1' then
                cr_state <= '0';
                last_cr  <= '1';
                nl_stb_r <= '0';
                loaded   <= '0';
            elsif i_stb = '1' and nl_busy_w = '0' then
                nl_stb_r <= i_stb;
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
                    cr_state <= '1';
                    last_cr  <= not i_stb;
                    nl_stb_r <= not i_stb;
                    loaded   <= '0';
                elsif cr_state = '1' then
                    cr_state <= '0';
                    nl_stb_r <= '1';
                    loaded   <= '1';
                else
                    loaded   <= '0';
                    nl_stb_r <= '0';
                end if;
            end if;
        end if;
    end process ctrl_proc;

    -- Pure datapath: unreset clock-only process (RST-11, RST-12)
    byte_proc : process (i_clk)
    begin
        if rising_edge(i_clk) then
            if i_reset = '0' then
                if i_stb = '1' and nl_busy_w = '0' then
                    nl_byte_r <= i_byte;
                elsif i_busy = '0' then
                    if last_cr = '0' then
                        nl_byte_r <= C_CR;
                    elsif cr_state = '1' then
                        nl_byte_r <= C_LF;
                    else
                        nl_byte_r <= C_IDLE;
                    end if;
                end if;
            end if;
        end if;
    end process byte_proc;

end architecture rtl;
