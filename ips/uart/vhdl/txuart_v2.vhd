--------------------------------------------------------------------------------
-- Entity      : txuart_v2
-- Standard    : VHDL-93
-- Translated  : from ips/uart/hdl/txuart_v2.v. The 1:1 translation (proven
--               equal to the Verilog, tests/test_uart_vhdl.py) is ref/txuart_v2.vhd.
--               The FORMAL section of the Verilog original is not translated.
-- Reset       : docs/RESET_STANDARD.md (roadmap step 1.2), checked equal to ref/
--               after reset (bounded V3, vhdl/verif/reset_v3.py). rst_n replaces the
--               synchronous i_reset of the original (axiluart_v2, its only user,
--               leaves it unconnected). It resets asynchronously, to the values the
--               original's i_reset gives: the CTS synchronizer, the state machine,
--               the baud counter and last_state (RST-09), and the TX line to idle
--               '1' (RST-19). r_setup, which the original only initialises, resets
--               to INITIAL_SETUP. lcl_data and calc_parity are
--               loaded while idle, before they are used, and are not reset
--               (RST-11). No initial values (RST-07).
--
-- Original    : txuart.v of wbuart32 (a full featured UART with simulator),
--               parity polarity fixed (v2, see calc_parity)
-- Purpose     : Transmit outputs over a single UART line.
--
--   To interface with this module, connect it to your system clock, pass it
--   the 31 bit setup register (defined below) and the byte of data you wish
--   to transmit. Strobe the i_wr line high for one clock cycle, and your
--   data will be off. Wait until the 'o_busy' line is low before strobing
--   the i_wr line again--this implementation has NO BUFFER, so strobing i_wr
--   while the core is busy will just cause your data to be lost. The output
--   will be placed on the o_uart_tx output line. If you wish to set/send a
--   break condition, assert the i_break line otherwise leave it low.
--   There is an asynchronous reset line, logic low (rst_n).
--
--   i_setup[30]    zero to use hardware flow control, one to ignore it
--   i_setup[29:28] data bits: 00 = 8, 01 = 7, 10 = 6, 11 = 5
--   i_setup[27]    one for two stop bits
--   i_setup[26]    one to include a parity bit
--   i_setup[25]    one for a fixed parity bit (mark / space)
--   i_setup[24]    fixed parity: 1 mark / 0 space; else 1 even / 0 odd
--   i_setup[23:0]  clocks per baud (e.g. 200 MHz / 115200 = 1736)
--
-- Creator     : Dan Gisselquist, Ph.D., Gisselquist Technology, LLC
--------------------------------------------------------------------------------
-- Copyright (C) 2015-2024, Gisselquist Technology, LLC
--
-- This program is free software (firmware): you can redistribute it and/or
-- modify it under the terms of the GNU General Public License as published
-- by the Free Software Foundation, either version 3 of the License, or (at
-- your option) any later version.
--
-- This program is distributed in the hope that it will be useful, but WITHOUT
-- ANY WARRANTY; without even the implied warranty of MERCHANTIBILITY or
-- FITNESS FOR A PARTICULAR PURPOSE.  See the GNU General Public License
-- for more details.
--
-- You should have received a copy of the GNU General Public License along
-- with this program.  If not, see <http://www.gnu.org/licenses/>.
--
-- License:  GPL, v3, as defined and found on www.gnu.org,
--           http://www.gnu.org/licenses/gpl.html
--------------------------------------------------------------------------------
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

entity txuart_v2 is
    generic (
        INITIAL_SETUP : std_logic_vector(30 downto 0) := std_logic_vector(to_unsigned(868, 31))
    );
    port (
        i_clk     : in  std_logic;
        rst_n     : in  std_logic;      -- asynchronous reset, active low
        i_setup   : in  std_logic_vector(30 downto 0);
        i_break   : in  std_logic;
        i_wr      : in  std_logic;
        i_data    : in  std_logic_vector(7 downto 0);
        -- Hardware flow control Ready-To-Send bit. Set this to one to use
        -- the core without flow control. (A more appropriate name would be
        -- the Ready-To-Receive bit ...)
        i_cts_n   : in  std_logic;
        -- And the UART output line itself
        o_uart_tx : out std_logic;
        -- A line to tell others when we are ready to accept data. If
        -- (i_wr)&&(!o_busy) is ever true, then the core has accepted a
        -- byte for transmission.
        o_busy    : out std_logic
    );
end entity txuart_v2;

architecture rtl of txuart_v2 is

    constant TXU_BIT_ZERO    : unsigned(3 downto 0) := x"0";
    constant TXU_BIT_ONE     : unsigned(3 downto 0) := x"1";
    constant TXU_BIT_TWO     : unsigned(3 downto 0) := x"2";
    constant TXU_BIT_THREE   : unsigned(3 downto 0) := x"3";
    constant TXU_BIT_SEVEN   : unsigned(3 downto 0) := x"7";
    constant TXU_PARITY      : unsigned(3 downto 0) := x"8";
    constant TXU_STOP        : unsigned(3 downto 0) := x"9";
    constant TXU_SECOND_STOP : unsigned(3 downto 0) := x"A";
    constant TXU_BREAK       : unsigned(3 downto 0) := x"E";
    constant TXU_IDLE        : unsigned(3 downto 0) := x"F";

    signal r_setup           : std_logic_vector(30 downto 0);
    signal clocks_per_baud   : unsigned(27 downto 0);
    signal break_condition   : unsigned(27 downto 0);
    signal hw_flow_control   : std_logic;
    signal i_data_bits       : std_logic_vector(1 downto 0);
    signal dblstop           : std_logic;
    signal use_parity        : std_logic;
    signal fixd_parity       : std_logic;
    signal parity_odd        : std_logic;
    signal fixdp_value       : std_logic;

    signal baud_counter      : unsigned(27 downto 0);
    signal state             : unsigned(3 downto 0);
    signal lcl_data          : std_logic_vector(7 downto 0);
    signal calc_parity       : std_logic;
    signal r_busy            : std_logic;
    signal zero_baud_counter : std_logic;
    signal last_state        : std_logic;
    signal uart_tx           : std_logic;
    signal q_cts_n           : std_logic;
    signal qq_cts_n          : std_logic;
    signal ck_cts            : std_logic;

begin

    clocks_per_baud <= x"0" & unsigned(r_setup(23 downto 0));
    break_condition <= unsigned(r_setup(23 downto 0)) & x"0";
    hw_flow_control <= not r_setup(30);
    i_data_bits     <= i_setup(29 downto 28);
    dblstop         <= r_setup(27);
    use_parity      <= r_setup(26);
    fixd_parity     <= r_setup(25);
    parity_odd      <= r_setup(24);
    fixdp_value     <= r_setup(24);

    -- CTS: ck_cts
    -- First step ... handle any hardware flow control, if so enabled. Clock in
    -- the flow control data, two clocks to avoid metastability. Default to
    -- using hardware flow control (uart_setup[30]==0 to use it).
    cts : process (i_clk, rst_n)
    begin
        if rst_n = '0' then
            qq_cts_n <= '1';
            q_cts_n  <= '1';
            ck_cts   <= '0';
        elsif rising_edge(i_clk) then
            qq_cts_n <= q_cts_n;
            q_cts_n  <= i_cts_n;
            ck_cts   <= (not qq_cts_n) or (not hw_flow_control);
        end if;
    end process;

    -- r_busy, state
    fsm : process (i_clk, rst_n)
    begin
        if rst_n = '0' then
            r_busy <= '1';
            state  <= TXU_IDLE;
        elsif rising_edge(i_clk) then
            if i_break = '1' then
                state  <= TXU_BREAK;
                r_busy <= '1';
            elsif zero_baud_counter = '0' then
                -- r_busy needs to be set coming into here
                r_busy <= '1';
            elsif state = TXU_BREAK then
                state  <= TXU_IDLE;
                r_busy <= not ck_cts;
            elsif state = TXU_IDLE then
                if i_wr = '1' and r_busy = '0' then
                    -- Immediately start us off with a start bit
                    r_busy <= '1';
                    case i_data_bits is
                        when "00"   => state <= TXU_BIT_ZERO;
                        when "01"   => state <= TXU_BIT_ONE;
                        when "10"   => state <= TXU_BIT_TWO;
                        when others => state <= TXU_BIT_THREE;
                    end case;
                else
                    -- Stay in idle
                    r_busy <= not ck_cts;
                end if;
            else
                -- One clock tick in each of these states ...
                r_busy <= '1';
                if state(3) = '0' then
                    -- First 8 bits
                    if state = TXU_BIT_SEVEN then
                        if use_parity = '1' then
                            state <= TXU_PARITY;
                        else
                            state <= TXU_STOP;
                        end if;
                    else
                        state <= state + 1;
                    end if;
                elsif state = TXU_PARITY then
                    state <= TXU_STOP;
                elsif state = TXU_STOP then
                    -- two stop bit(s)
                    if dblstop = '1' then
                        state <= TXU_SECOND_STOP;
                    else
                        state <= TXU_IDLE;
                    end if;
                else
                    -- TXU_SECOND_STOP and default: go back to idle. Still r_busy,
                    -- since we need to wait for the baud clock to finish counting
                    -- out this last bit.
                    state <= TXU_IDLE;
                end if;
            end if;
        end if;
    end process;

    o_busy <= r_busy;

    -- r_setup
    -- Our setup register. Accept changes between any pair of transmitted words.
    setup : process (i_clk, rst_n)
    begin
        if rst_n = '0' then
            r_setup <= INITIAL_SETUP;
        elsif rising_edge(i_clk) then
            if r_busy = '0' then
                r_setup <= i_setup;
            end if;
        end if;
    end process;

    -- lcl_data
    -- Our working copy of i_data, shifted right at every baud change. Loaded
    -- whenever the transmitter is idle, so it is not reset (RST-11).
    shifter : process (i_clk)
    begin
        if rising_edge(i_clk) then
            if r_busy = '0' then
                lcl_data <= i_data;
            elsif zero_baud_counter = '1' then
                lcl_data <= '0' & lcl_data(7 downto 1);
            end if;
        end if;
    end process;

    -- o_uart_tx
    --   '0' on any break condition
    --   '0' on a start bit (IDLE, write, and not busy)
    --   lcl_data[0] during any data transfer, but only at the baud change
    --   PARITY during the parity bit
    --   '1' at all other times (stop bits, idle, etc)
    --   The line drives a pin: idle '1' during reset (RST-19).
    txd : process (i_clk, rst_n)
    begin
        if rst_n = '0' then
            uart_tx <= '1';
        elsif rising_edge(i_clk) then
            if i_break = '1' or (i_wr = '1' and r_busy = '0') then
                uart_tx <= '0';
            elsif zero_baud_counter = '1' then
                if state(3) = '0' then
                    uart_tx <= lcl_data(0);
                elsif state = TXU_PARITY then
                    uart_tx <= calc_parity;
                else
                    uart_tx <= '1';
                end if;
            end if;
        end if;
    end process;

    o_uart_tx <= uart_tx;

    -- calc_parity
    -- Fixed parity: the fixed parity value (r_setup[24]). Otherwise the GF2
    -- sum of all the data bits (plus one for odd parity).
    -- v2: the original seeded calc_parity with i_setup[24] (1 = even), which
    -- produced odd parity for "even" and vice versa. Even parity is the XOR
    -- of the data bits, so the seed is not bit 24.
    -- Loaded whenever the transmitter is idle, so it is not reset (RST-11).
    parity : process (i_clk)
    begin
        if rising_edge(i_clk) then
            if r_busy = '0' then
                calc_parity <= not i_setup(24);
            elsif fixd_parity = '1' then
                calc_parity <= fixdp_value;
            elsif zero_baud_counter = '1' then
                if state(3) = '0' then
                    -- First 8 bits of msg
                    calc_parity <= calc_parity xor lcl_data(0);
                elsif state = TXU_IDLE then
                    calc_parity <= not parity_odd;
                end if;
            end if;
            -- (the original's last branch, "else if (!r_busy)", can never be taken here)
        end if;
    end process;

    -- baud_counter, zero_baud_counter
    -- Bits last clocks_per_baud clocks. zero_baud_counter is a flag that is
    -- true anytime baud_counter is zero: the logic above then steps to the
    -- next bit. After a break or a reset we wait 16 baud intervals before a
    -- start bit; in the idle state the counter stops, so that a request to
    -- transmit starts at once.
    baud : process (i_clk, rst_n)
    begin
        if rst_n = '0' then
            -- Give ourselves 16 bauds before being ready
            baud_counter      <= unsigned(INITIAL_SETUP(23 downto 0)) & x"0";
            zero_baud_counter <= '0';
        elsif rising_edge(i_clk) then
            if i_break = '1' then
                -- Give ourselves 16 bauds before being ready
                baud_counter      <= break_condition;
                zero_baud_counter <= '0';
            else
                if baud_counter = 1 then
                    zero_baud_counter <= '1';
                else
                    zero_baud_counter <= '0';
                end if;

                if zero_baud_counter = '0' then
                    baud_counter <= baud_counter - 1;
                elsif state = TXU_BREAK then
                    baud_counter      <= (others => '0');
                    zero_baud_counter <= '1';
                elsif state = TXU_IDLE then
                    if i_wr = '1' and r_busy = '0' then
                        baud_counter      <= unsigned(x"0" & i_setup(23 downto 0)) - 1;
                        zero_baud_counter <= '0';
                    else
                        baud_counter      <= (others => '0');
                        zero_baud_counter <= '1';
                    end if;
                elsif last_state = '1' then
                    baud_counter <= clocks_per_baud - 2;
                else
                    baud_counter <= clocks_per_baud - 1;
                end if;
            end if;
        end if;
    end process;

    -- last_state
    last : process (i_clk, rst_n)
    begin
        if rst_n = '0' then
            last_state <= '0';
        elsif rising_edge(i_clk) then
            if dblstop = '1' then
                if state = TXU_SECOND_STOP then
                    last_state <= '1';
                else
                    last_state <= '0';
                end if;
            elsif state = TXU_STOP then
                last_state <= '1';
            else
                last_state <= '0';
            end if;
        end if;
    end process;

end architecture rtl;
