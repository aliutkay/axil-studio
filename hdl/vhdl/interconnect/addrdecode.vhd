--------------------------------------------------------------------------------
-- Entity      : addrdecode
-- Standard    : VHDL-93
-- Translated  : from hdl/v2005/interconnect/addrdecode.v. The 1:1 translation
--               (proven equal to the Verilog, tests/test_addrdecode_vhdl.py)
--               is ref/addrdecode.vhd.
--               The formal section of the Verilog original is not translated.
-- Reset       : docs/RESET_STANDARD.md (roadmap step 3.1), proven equal to ref/
--               after reset (V3, hdl/vhdl/interconnect/verif/xbar_reset_v3.py). rst_n
--               replaces the synchronous i_reset of the original: it resets
--               r_valid and r_decode asynchronously (RST-09, RST-21). r_addr
--               and r_data are datapath and are not reset when OPT_LOWPOWER is
--               false (RST-11, RST-12); with OPT_LOWPOWER they reset
--               asynchronously to zero (two generate branches, since the reset
--               branch may not test a generic, RST-13). No initial values
--               (RST-07).
--
-- Original    : addrdecode.v of WB2AXIPSP (bus bridges and other odds and ends)
-- Purpose     : Supports bus crossbars by answering the question, which slave
--               does the current address need to be routed to? Requests are
--               pipelined using valid/!stall handshaking. For those familiar
--               with AXI, READY=!STALL. The outgoing stream is identical to the
--               incoming one, save for the (new) o_decode field. This is a
--               bitmask containing one bit for each slave that the request
--               might be routed to, and one extra bit to indicate no slaves
--               matched.
--
-- Generics    : NS              number of slaves (1 .. 64)
--               AW              address width in bits (1 .. 64)
--               DW              sideband data width in bits
--               SLAVE_ADDR      packed slave base addresses, low NS*AW bits
--                               used (slave i in [(i+1)*AW-1 downto i*AW])
--               SLAVE_MASK      packed slave address masks, low NS*AW bits
--                               used (slave i in [(i+1)*AW-1 downto i*AW])
--               ACCESS_ALLOWED  per-slave access enable mask, low NS bits used
--               OPT_REGISTERED  register decoded outputs (adds 1 clock latency)
--               OPT_LOWPOWER    zero o_addr/o_data/o_decode when not valid
--
-- Note        : VHDL-93 generics cannot depend on other generics, so
--               SLAVE_ADDR and SLAVE_MASK have fixed 2048-bit width (supporting
--               NS * AW <= 2048) and ACCESS_ALLOWED has fixed 64-bit width.
--               Only the low NS*AW and NS bits are read.
--
-- Creator     : Dan Gisselquist, Ph.D., Gisselquist Technology, LLC
--------------------------------------------------------------------------------
-- Copyright (C) 2019-2025, Gisselquist Technology, LLC
--
-- This file is part of the WB2AXIP project.
--
-- The WB2AXIP project contains free software and gateware, licensed under the
-- Apache License, Version 2.0 (the "License"). You may not use this project,
-- or this file, except in compliance with the License. You may obtain a copy
-- of the License at
--
--     http://www.apache.org/licenses/LICENSE-2.0
--
-- Unless required by applicable law or agreed to in writing, software
-- distributed under the License is distributed on an "AS IS" BASIS, WITHOUT
-- WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied. See the
-- License for the specific language governing permissions and limitations
-- under the License.
--
-- VHDL-93 translation for AXIL Studio; it is a derived work under the same
-- licence.
--------------------------------------------------------------------------------

library ieee;
use ieee.std_logic_1164.all;

entity addrdecode is
    generic (
        NS             : positive range 1 to 64           := 8;
        AW             : positive range 1 to 64           := 32;
        DW             : positive range 1 to integer'high := 38;
        SLAVE_ADDR     : std_logic_vector(2047 downto 0)  :=
            x"00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_E0000000_C0000000_A0000000_80000000_60000000_40000000_20000000_00000000";
        SLAVE_MASK     : std_logic_vector(2047 downto 0)  :=
            x"00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_E0000000_E0000000_E0000000_E0000000_E0000000_E0000000_F0000000_F0000000";
        ACCESS_ALLOWED : std_logic_vector(63 downto 0)    := (others => '1');
        OPT_REGISTERED : boolean                          := false;
        OPT_LOWPOWER   : boolean                          := false
    );
    port (
        i_clk    : in  std_logic;
        rst_n    : in  std_logic;    -- asynchronous reset, active low
        --
        i_valid  : in  std_logic;
        o_stall  : out std_logic;
        i_addr   : in  std_logic_vector(AW-1 downto 0);
        i_data   : in  std_logic_vector(DW-1 downto 0);
        --
        o_valid  : out std_logic;
        i_stall  : in  std_logic;
        o_decode : out std_logic_vector(NS downto 0);
        o_addr   : out std_logic_vector(AW-1 downto 0);
        o_data   : out std_logic_vector(DW-1 downto 0)
    );
end entity addrdecode;

architecture rtl of addrdecode is

    constant ZERO_ADDR : std_logic_vector(AW-1 downto 0) := (others => '0');

    -- OPT_NONESEL controls whether or not a "no-slave identified" slave should
    -- be created. To avoid a "no-slave selected" output, slave zero must have
    -- no mask bits set and must allow access.
    constant OPT_NONESEL : boolean := (ACCESS_ALLOWED(0) = '0')
                                      or (SLAVE_MASK(AW-1 downto 0) /= ZERO_ADDR);

    function or_reduce(v : std_logic_vector) return std_logic is
        variable r : std_logic := '0';
    begin
        for k in v'range loop
            r := r or v(k);
        end loop;
        return r;
    end function;

    signal request    : std_logic_vector(NS downto 0);
    signal prerequest : std_logic_vector(NS-1 downto 0);

begin

    ----------------------------------------------------------------------------
    -- prerequest
    ----------------------------------------------------------------------------
    process (i_addr)
        variable addr_s : std_logic_vector(AW-1 downto 0);
        variable mask_s : std_logic_vector(AW-1 downto 0);
    begin
        for iM in 0 to NS-1 loop
            addr_s := SLAVE_ADDR((iM+1)*AW-1 downto iM*AW);
            mask_s := SLAVE_MASK((iM+1)*AW-1 downto iM*AW);
            if (((i_addr xor addr_s) and mask_s) = ZERO_ADDR)
               and (ACCESS_ALLOWED(iM) = '1') then
                prerequest(iM) <= '1';
            else
                prerequest(iM) <= '0';
            end if;
        end loop;
    end process;

    ----------------------------------------------------------------------------
    -- request(NS-1 downto 0)
    ----------------------------------------------------------------------------
    no_default_request : if OPT_NONESEL generate
        signal r_request : std_logic_vector(NS-1 downto 0);
    begin
        process (i_valid, prerequest)
        begin
            for iM in 0 to NS-1 loop
                r_request(iM) <= i_valid and prerequest(iM);
            end loop;
        end process;

        request(NS-1 downto 0) <= r_request;
    end generate;

    single_slave : if (not OPT_NONESEL) and (NS = 1) generate
    begin
        request(0) <= i_valid;
    end generate;

    general_case : if (not OPT_NONESEL) and (NS > 1) generate
        signal r_request : std_logic_vector(NS-1 downto 0);
    begin
        process (i_valid, prerequest)
        begin
            for iM in 0 to NS-1 loop
                r_request(iM) <= i_valid and prerequest(iM);
            end loop;
            if or_reduce(prerequest(NS-1 downto 1)) = '1' then
                r_request(0) <= '0';
            end if;
        end process;

        request(NS-1 downto 0) <= r_request;
    end generate;

    ----------------------------------------------------------------------------
    -- request(NS)
    ----------------------------------------------------------------------------
    generate_nonsel_slave : if OPT_NONESEL generate
        constant ZERO_NS : std_logic_vector(NS-1 downto 0) := (others => '0');
    begin
        -- Note that none_sel will be considered an error condition in the
        -- follow-on processing. Therefore it's important to clear it if no
        -- request is pending.
        request(NS) <= '1' when (i_valid = '1') and (prerequest = ZERO_NS) else '0';
    end generate;

    no_nonesel_slave : if not OPT_NONESEL generate
    begin
        request(NS) <= '0';
    end generate;

    ----------------------------------------------------------------------------
    -- o_valid, o_addr, o_data, o_decode, o_stall
    ----------------------------------------------------------------------------
    gen_reg_outputs : if OPT_REGISTERED generate
        signal r_valid  : std_logic;
        signal r_stall  : std_logic;
        signal r_addr   : std_logic_vector(AW-1 downto 0);
        signal r_data   : std_logic_vector(DW-1 downto 0);
        signal r_decode : std_logic_vector(NS downto 0);
    begin
        -- o_valid (control path, RST-09, RST-21)
        reg_valid : process (i_clk, rst_n)
        begin
            if rst_n = '0' then
                r_valid <= '0';
            elsif rising_edge(i_clk) then
                if r_stall = '0' then
                    r_valid <= i_valid;
                end if;
            end if;
        end process;

        -- OPT_LOWPOWER: o_addr and o_data are zero while o_valid is low, including reset
        gen_addr_data_lowpower : if OPT_LOWPOWER generate
            reg_addr_data : process (i_clk, rst_n)
            begin
                if rst_n = '0' then
                    r_addr <= (others => '0');
                    r_data <= (others => '0');
                elsif rising_edge(i_clk) then
                    if ((r_valid = '0') or (i_stall = '0')) and (i_valid = '1') then
                        r_addr <= i_addr;
                        r_data <= i_data;
                    elsif i_stall = '0' then
                        r_addr <= (others => '0');
                        r_data <= (others => '0');
                    end if;
                end if;
            end process;
        end generate;

        -- Pure datapath when not OPT_LOWPOWER: valid with o_valid, not reset (RST-11, RST-12)
        gen_addr_data_plain : if not OPT_LOWPOWER generate
            reg_addr_data : process (i_clk)
            begin
                if rising_edge(i_clk) then
                    if (r_valid = '0') or (i_stall = '0') then
                        r_addr <= i_addr;
                        r_data <= i_data;
                    end if;
                end if;
            end process;
        end generate;

        -- o_decode (control path, RST-09)
        reg_decode : process (i_clk, rst_n)
        begin
            if rst_n = '0' then
                r_decode <= (others => '0');
            elsif rising_edge(i_clk) then
                if ((r_valid = '0') or (i_stall = '0'))
                      and ((i_valid = '1') or (not OPT_LOWPOWER)) then
                    r_decode <= request;
                elsif OPT_LOWPOWER and (i_stall = '0') then
                    r_decode <= (others => '0');
                end if;
            end if;
        end process;

        r_stall  <= r_valid and i_stall;
        o_valid  <= r_valid;
        o_stall  <= r_stall;
        o_decode <= r_decode;
        o_addr   <= r_addr;
        o_data   <= r_data;
    end generate;

    gen_combinatorial_outputs : if not OPT_REGISTERED generate
    begin
        o_valid  <= i_valid;
        o_stall  <= i_stall;
        o_addr   <= i_addr;
        o_data   <= i_data;
        o_decode <= request;
    end generate;

end architecture rtl;
