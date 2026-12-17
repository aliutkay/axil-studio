--------------------------------------------------------------------------------
-- Entity      : skidbuffer
-- Standard    : VHDL-93
-- Translated  : from hdl/v2005/common/skidbuffer.v. The 1:1 translation (proven
--               equal to the Verilog, tests/test_uart_vhdl.py) is
--               ips/uart/vhdl/ref/skidbuffer.vhd.
--               The formal section and the OPT_INITIAL generic of the Verilog
--               original are not translated.
-- Reset       : docs/RESET_STANDARD.md (roadmap step 1.2), proven equal to
--               ips/uart/vhdl/ref/skidbuffer.vhd after reset (V3,
--               ips/uart/vhdl/verif/reset_v3.py). rst_n (added port)
--               replaces the synchronous i_reset of the original, which every user
--               drove from its bus reset: it resets r_valid and ro_valid
--               asynchronously (RST-09). r_data is only read while r_valid is set
--               and is not reset (RST-11). ro_data drives o_data: it is reset only
--               with OPT_LOWPOWER, which promises a zero o_data while o_valid is low
--               (two generate branches, since the reset branch may not test a
--               generic, RST-13). No initial values (RST-07).
--
-- Original    : skidbuffer.v of WB2AXIPSP (bus bridges and other odds and ends)
-- Purpose     : A basic SKID buffer.
--
--   Skid buffers are required for high throughput AXI code, since the AXI
--   specification requires that all outputs be registered. This means that,
--   if there are any stall conditions calculated, it will take a clock cycle
--   before the stall can be propagated up stream. This means that the data
--   will need to be buffered for a cycle until the stall signal can make it
--   to the output.
--
--   On one end of this core, you have the i_valid and i_data inputs to
--   connect to your bus interface. There's also a registered o_ready signal
--   to signal stalls for the bus interface. The other end of the core has the
--   same basic interface, but it isn't registered. If at any time the
--   incoming !stall signal, i_ready, signals a stall, the incoming data is
--   placed into a buffer (r_data, with r_valid marking valid data in it).
--
-- Generics    : DW              data width
--               OPT_LOWPOWER    o_data and r_data are zero while their valid is low
--               OPT_OUTREG      the outputs are registered
--               OPT_PASSTHROUGH no buffer at all (used for formal verification only)
--
-- Creator     : Dan Gisselquist, Ph.D., Gisselquist Technology, LLC
--------------------------------------------------------------------------------
-- Copyright (C) 2019-2025, Gisselquist Technology, LLC
--
-- This file is part of the WB2AXIP project.
--
-- The WB2AXIP project contains free software and gateware, licensed under the
-- Apache License, Version 2.0 (the "License").  You may not use this project,
-- or this file, except in compliance with the License.  You may obtain a copy
-- of the License at
--
--      http://www.apache.org/licenses/LICENSE-2.0
--
-- Unless required by applicable law or agreed to in writing, software
-- distributed under the License is distributed on an "AS IS" BASIS, WITHOUT
-- WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.  See the
-- License for the specific language governing permissions and limitations
-- under the License.
--------------------------------------------------------------------------------
library ieee;
use ieee.std_logic_1164.all;

entity skidbuffer is
    generic (
        OPT_LOWPOWER    : boolean  := false;
        OPT_OUTREG      : boolean  := true;
        OPT_PASSTHROUGH : boolean  := false;
        DW              : positive := 8
    );
    port (
        i_clk   : in  std_logic;
        rst_n   : in  std_logic;    -- asynchronous reset, active low
        i_valid : in  std_logic;
        o_ready : out std_logic;
        i_data  : in  std_logic_vector(DW-1 downto 0);
        o_valid : out std_logic;
        i_ready : in  std_logic;
        o_data  : out std_logic_vector(DW-1 downto 0)
    );
end entity skidbuffer;

architecture rtl of skidbuffer is
begin

    passthrough : if OPT_PASSTHROUGH generate
        o_valid <= i_valid;
        o_ready <= i_ready;
        o_data  <= (others => '0') when i_valid = '0' and OPT_LOWPOWER else i_data;
    end generate;

    logic : if not OPT_PASSTHROUGH generate
        signal r_valid : std_logic;
        signal r_data  : std_logic_vector(DW-1 downto 0);
        signal ready   : std_logic;
        signal valid   : std_logic;
    begin

        -- r_valid: incoming data while the output is stalled
        buf_valid : process (i_clk, rst_n)
        begin
            if rst_n = '0' then
                r_valid <= '0';
            elsif rising_edge(i_clk) then
                if (i_valid = '1' and ready = '1') and (valid = '1' and i_ready = '0') then
                    r_valid <= '1';
                elsif i_ready = '1' then
                    r_valid <= '0';
                end if;
            end if;
        end process;

        -- r_data: datapath, read only while r_valid is set (RST-11)
        buf_data : process (i_clk)
        begin
            if rising_edge(i_clk) then
                if OPT_LOWPOWER and (valid = '0' or i_ready = '1') then
                    r_data <= (others => '0');
                elsif (not OPT_LOWPOWER or not OPT_OUTREG or i_valid = '1') and ready = '1' then
                    r_data <= i_data;
                end if;
            end if;
        end process;

        ready   <= not r_valid;
        o_ready <= ready;
        o_valid <= valid;

        -- Outputs combinatorially determined from inputs. As in the original,
        -- o_valid is low during reset.
        net_output : if not OPT_OUTREG generate
        begin
            valid  <= rst_n and (i_valid or r_valid);
            o_data <= r_data when r_valid = '1' else
                      i_data when not OPT_LOWPOWER or i_valid = '1' else
                      (others => '0');
        end generate;

        -- Registered outputs
        reg_output : if OPT_OUTREG generate
            signal ro_valid : std_logic;
            signal ro_data  : std_logic_vector(DW-1 downto 0);
        begin
            out_valid : process (i_clk, rst_n)
            begin
                if rst_n = '0' then
                    ro_valid <= '0';
                elsif rising_edge(i_clk) then
                    if ro_valid = '0' or i_ready = '1' then
                        ro_valid <= i_valid or r_valid;
                    end if;
                end if;
            end process;

            -- OPT_LOWPOWER: o_data is zero while o_valid is low, also in reset
            out_data_lowpower : if OPT_LOWPOWER generate
                out_data : process (i_clk, rst_n)
                begin
                    if rst_n = '0' then
                        ro_data <= (others => '0');
                    elsif rising_edge(i_clk) then
                        if ro_valid = '0' or i_ready = '1' then
                            if r_valid = '1' then
                                ro_data <= r_data;
                            elsif i_valid = '1' then
                                ro_data <= i_data;
                            else
                                ro_data <= (others => '0');
                            end if;
                        end if;
                    end if;
                end process;
            end generate;

            -- otherwise o_data is datapath, valid with o_valid (RST-11)
            out_data_plain : if not OPT_LOWPOWER generate
                out_data : process (i_clk)
                begin
                    if rising_edge(i_clk) then
                        if ro_valid = '0' or i_ready = '1' then
                            if r_valid = '1' then
                                ro_data <= r_data;
                            else
                                ro_data <= i_data;
                            end if;
                        end if;
                    end if;
                end process;
            end generate;

            valid  <= ro_valid;
            o_data <= ro_data;
        end generate;

    end generate;

end architecture rtl;
