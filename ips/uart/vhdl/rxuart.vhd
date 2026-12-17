--------------------------------------------------------------------------------
-- Entity      : rxuart
-- Standard    : VHDL-93
-- Translated  : from hdl/v2005/wbuart32/rxuart.v. The 1:1 translation (proven
--               equal to the Verilog, tests/test_uart_vhdl.py) is ref/rxuart.vhd.
--               The FORMAL section of the Verilog original is not translated.
-- Reset       : docs/RESET_STANDARD.md (roadmap step 1.2), checked equal to ref/
--               after reset (bounded V3, vhdl/verif/reset_v3.py). rst_n (added port)
--               resets asynchronously every register that i_reset resets, to the
--               same value (RST-09); zero_baud_counter, which the original only
--               initialises, resets to '0'. i_rx_reset (renamed from i_reset)
--               stays a synchronous receiver reset (RST-14). The shift register
--               data_reg is datapath and is not reset (RST-11). No initial
--               values (RST-07).
--
-- Original    : rxuart.v of wbuart32 (a full featured UART with simulator)
-- Purpose     : Receive and decode inputs from a single UART line.
--
--   To interface with this module, connect it to your system clock, pass it
--   the setup register (the same as txuart_v2: bits [29:28] data bits, [27]
--   two stop bits, [26] parity, [25] fixed parity, [24] even / mark, [23:0]
--   clocks per baud), and the UART input. Set the setup register to the
--   number of clocks per baud. When data is ready, o_wr will strobe high for
--   one clock. If you have no parity, you'll want to ignore o_parity_err.
--   o_break is high while a break condition (the line held low for longer
--   than a word) lasts; o_frame_err shows a stop bit that was not high.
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

entity rxuart is
    generic (
        -- 8 data bits, no parity, (at least 1) stop bit
        INITIAL_SETUP : std_logic_vector(30 downto 0) := std_logic_vector(to_unsigned(868, 31))
    );
    port (
        i_clk        : in  std_logic;
        rst_n        : in  std_logic;   -- asynchronous reset, active low
        i_rx_reset   : in  std_logic;   -- synchronous receiver reset
        i_setup      : in  std_logic_vector(30 downto 0);
        i_uart_rx    : in  std_logic;
        o_wr         : out std_logic;
        o_data       : out std_logic_vector(7 downto 0);
        o_break      : out std_logic;
        o_parity_err : out std_logic;
        o_frame_err  : out std_logic;
        o_ck_uart    : out std_logic
    );
end entity rxuart;

architecture rtl of rxuart is

    -- States (@ baud counter == 0)
    --   0     First bit arrives
    --   ..7   Bits arrive
    --   8     Parity bit
    --   9     Stop bit (x1)
    --   a     Stop bit (x2)
    --   d     Break condition
    --   e     Waiting for the line to go idle (after a reset or a frame error)
    --   f     Idle state
    constant RXU_BIT_ZERO    : unsigned(3 downto 0) := x"0";
    constant RXU_BIT_ONE     : unsigned(3 downto 0) := x"1";
    constant RXU_BIT_TWO     : unsigned(3 downto 0) := x"2";
    constant RXU_BIT_THREE   : unsigned(3 downto 0) := x"3";
    constant RXU_BIT_SEVEN   : unsigned(3 downto 0) := x"7";
    constant RXU_PARITY      : unsigned(3 downto 0) := x"8";
    constant RXU_STOP        : unsigned(3 downto 0) := x"9";
    constant RXU_SECOND_STOP : unsigned(3 downto 0) := x"A";
    constant RXU_BREAK       : unsigned(3 downto 0) := x"D";
    constant RXU_RESET_IDLE  : unsigned(3 downto 0) := x"E";
    constant RXU_IDLE        : unsigned(3 downto 0) := x"F";

    signal r_setup           : std_logic_vector(29 downto 0);
    signal clocks_per_baud   : unsigned(23 downto 0);
    signal half_baud         : unsigned(23 downto 0);
    signal break_condition   : unsigned(27 downto 0);
    signal data_bits         : std_logic_vector(1 downto 0);
    signal dblstop           : std_logic;
    signal use_parity        : std_logic;
    signal fixd_parity       : std_logic;
    signal parity_even       : std_logic;

    signal state             : unsigned(3 downto 0);
    signal baud_counter      : unsigned(23 downto 0);
    signal zero_baud_counter : std_logic;
    signal q_uart            : std_logic;
    signal qq_uart           : std_logic;
    signal ck_uart           : std_logic;
    signal chg_counter       : unsigned(27 downto 0);
    signal line_synch        : std_logic;
    signal half_baud_time    : std_logic;
    signal data_reg          : std_logic_vector(7 downto 0);
    signal calc_parity       : std_logic;
    signal pre_wr            : std_logic;

    signal wr                : std_logic;
    signal data              : std_logic_vector(7 downto 0);
    signal break_s           : std_logic;
    signal parity_err        : std_logic;
    signal frame_err         : std_logic;

begin

    clocks_per_baud <= unsigned(r_setup(23 downto 0));
    data_bits       <= r_setup(29 downto 28);
    dblstop         <= r_setup(27);
    use_parity      <= r_setup(26);
    fixd_parity     <= r_setup(25);
    parity_even     <= r_setup(24);
    break_condition <= unsigned(r_setup(23 downto 0)) & x"0";
    half_baud       <= unsigned('0' & r_setup(23 downto 1)) - 1;

    -- ck_uart
    -- Since this is an asynchronous receiver, we register the input a couple
    -- of clocks over to avoid any problems with metastability, and then
    -- ignore all but ck_uart.
    sync : process (i_clk, rst_n)
    begin
        if rst_n = '0' then
            ck_uart <= '0';
            qq_uart <= '0';
            q_uart  <= '0';
        elsif rising_edge(i_clk) then
            if i_rx_reset = '1' then
                ck_uart <= '0';
                qq_uart <= '0';
                q_uart  <= '0';
            else
                ck_uart <= qq_uart;
                qq_uart <= q_uart;
                q_uart  <= i_uart_rx;
            end if;
        end if;
    end process;

    -- In case anyone else wants this clocked, stabilized value
    o_ck_uart <= ck_uart;

    -- chg_counter
    -- The number of clocks since the last change: used to find a break or an
    -- idle line.
    changes : process (i_clk, rst_n)
    begin
        if rst_n = '0' then
            chg_counter <= (others => '0');
        elsif rising_edge(i_clk) then
            if i_rx_reset = '1' then
                chg_counter <= (others => '0');
            elsif qq_uart /= ck_uart then
                chg_counter <= (others => '0');
            elsif chg_counter < break_condition then
                chg_counter <= chg_counter + 1;
            end if;
        end if;
    end process;

    -- o_break: the line held low for longer than a data word
    -- line_synch: the line held high for longer than a data word (between characters)
    -- half_baud_time: in the middle of a start bit
    line_state : process (i_clk, rst_n)
    begin
        if rst_n = '0' then
            break_s        <= '0';
            line_synch     <= '0';
            half_baud_time <= '0';
        elsif rising_edge(i_clk) then
            if i_rx_reset = '1' then
                break_s        <= '0';
                line_synch     <= '0';
                half_baud_time <= '0';
            else
                if chg_counter >= break_condition and ck_uart = '0' then
                    break_s <= '1';
                else
                    break_s <= '0';
                end if;
                if chg_counter >= break_condition and ck_uart = '1' then
                    line_synch <= '1';
                else
                    line_synch <= '0';
                end if;
                if ck_uart = '0' and chg_counter >= (x"0" & half_baud) then
                    half_baud_time <= '1';
                else
                    half_baud_time <= '0';
                end if;
            end if;
        end if;
    end process;

    o_break <= break_s;

    -- r_setup
    -- The setup may change at any time outside of receiving a character.
    setup : process (i_clk, rst_n)
    begin
        if rst_n = '0' then
            r_setup <= INITIAL_SETUP(29 downto 0);
        elsif rising_edge(i_clk) then
            if i_rx_reset = '1' then
                r_setup <= INITIAL_SETUP(29 downto 0);
            elsif state >= RXU_RESET_IDLE then
                r_setup <= i_setup(29 downto 0);
            end if;
        end if;
    end process;

    -- state -- the monster state machine
    --   RESET -> RESET_IDLE -> (when line is idle) -> IDLE
    --   IDLE -> bit 0 -> bit 1 -> bit_{ndatabits} ->
    --           (optional) PARITY -> STOP -> (optional) SECOND_STOP -> IDLE
    --   ANY -> (on break) BREAK -> IDLE
    fsm : process (i_clk, rst_n)
    begin
        if rst_n = '0' then
            state <= RXU_RESET_IDLE;
        elsif rising_edge(i_clk) then
            if i_rx_reset = '1' then
                state <= RXU_RESET_IDLE;
            elsif state = RXU_RESET_IDLE then
                if line_synch = '1' then
                    -- Goto idle state from a reset
                    state <= RXU_IDLE;
                end if;
            elsif break_s = '1' then
                -- We are in a break condition
                state <= RXU_BREAK;
            elsif state = RXU_BREAK then
                -- Goto idle state following return ck_uart going high
                if ck_uart = '1' then
                    state <= RXU_IDLE;
                end if;
            elsif state = RXU_IDLE then
                -- Idle state, independent of baud counter
                if ck_uart = '0' and half_baud_time = '1' then
                    -- We are in the center of a valid start bit
                    case data_bits is
                        when "00"   => state <= RXU_BIT_ZERO;
                        when "01"   => state <= RXU_BIT_ONE;
                        when "10"   => state <= RXU_BIT_TWO;
                        when others => state <= RXU_BIT_THREE;
                    end case;
                end if;
            elsif zero_baud_counter = '1' then
                if state < RXU_BIT_SEVEN then
                    -- Data arrives least significant bit first
                    state <= state + 1;
                elsif state = RXU_BIT_SEVEN then
                    if use_parity = '1' then
                        state <= RXU_PARITY;
                    else
                        state <= RXU_STOP;
                    end if;
                elsif state = RXU_PARITY then
                    state <= RXU_STOP;
                elsif state = RXU_STOP then
                    -- Stop (or parity) bit(s)
                    if ck_uart = '0' then
                        -- On frame error, wait 4 ch idle
                        state <= RXU_RESET_IDLE;
                    elsif dblstop = '1' then
                        state <= RXU_SECOND_STOP;
                    else
                        state <= RXU_IDLE;
                    end if;
                else
                    -- state must equal RXU_SECOND_STOP
                    if ck_uart = '0' then
                        -- On frame error, wait 4 ch idle
                        state <= RXU_RESET_IDLE;
                    else
                        state <= RXU_IDLE;
                    end if;
                end if;
            end if;
        end if;
    end process;

    -- data_reg -- data bit capture: shift at every baud interval but the
    -- parity bit; whatever it holds outside a byte does not matter, so it is
    -- not reset (RST-11).
    capture : process (i_clk)
    begin
        if rising_edge(i_clk) then
            if zero_baud_counter = '1' and state /= RXU_PARITY then
                data_reg <= ck_uart & data_reg(7 downto 1);
            end if;
        end if;
    end process;

    -- calc_parity: the exclusive-OR of all bits so far, cleared in idle
    parity_calc : process (i_clk, rst_n)
    begin
        if rst_n = '0' then
            calc_parity <= '0';
        elsif rising_edge(i_clk) then
            if i_rx_reset = '1' then
                calc_parity <= '0';
            elsif state = RXU_IDLE then
                calc_parity <= '0';
            elsif zero_baud_counter = '1' then
                calc_parity <= calc_parity xor ck_uart;
            end if;
        end if;
    end process;

    -- o_parity_err -- set during the parity bit interval, read during the
    -- last stop bit interval, cleared on BREAK, RESET_IDLE, or IDLE states.
    parity_check : process (i_clk, rst_n)
    begin
        if rst_n = '0' then
            parity_err <= '0';
        elsif rising_edge(i_clk) then
            if i_rx_reset = '1' then
                parity_err <= '0';
            elsif zero_baud_counter = '1' and state = RXU_PARITY then
                if fixd_parity = '1' then
                    -- Fixed parity bit--independent of any data value
                    parity_err <= ck_uart xor parity_even;
                elsif parity_even = '1' then
                    -- Parity even: the XOR of all bits including the parity bit must be zero
                    parity_err <= calc_parity xor ck_uart;
                else
                    -- Parity odd: the parity bit must equal the XOR of all the data bits
                    parity_err <= not (calc_parity xor ck_uart);
                end if;
            elsif state >= RXU_BREAK then
                parity_err <= '0';
            end if;
        end if;
    end process;

    o_parity_err <= parity_err;

    -- o_frame_err -- a stop bit (or second stop bit) not high midway through
    -- the stop baud interval; cleared under all other circumstances.
    frame_check : process (i_clk, rst_n)
    begin
        if rst_n = '0' then
            frame_err <= '0';
        elsif rising_edge(i_clk) then
            if i_rx_reset = '1' then
                frame_err <= '0';
            elsif zero_baud_counter = '1' and (state = RXU_STOP or state = RXU_SECOND_STOP) then
                frame_err <= frame_err or not ck_uart;
            elsif zero_baud_counter = '1' or state >= RXU_BREAK then
                frame_err <= '0';
            end if;
        end if;
    end process;

    o_frame_err <= frame_err;

    -- pre_wr, o_data
    -- At the end of a stop bit, copy data_reg into o_data. o_wr follows on the
    -- next baud interval, once a frame error on the second stop bit is known.
    output : process (i_clk, rst_n)
    begin
        if rst_n = '0' then
            pre_wr <= '0';
            data   <= x"00";
        elsif rising_edge(i_clk) then
            if i_rx_reset = '1' then
                pre_wr <= '0';
                data   <= x"00";
            elsif zero_baud_counter = '1' and state = RXU_STOP then
                pre_wr <= '1';
                case data_bits is
                    when "00"   => data <= data_reg;
                    when "01"   => data <= '0' & data_reg(7 downto 1);
                    when "10"   => data <= "00" & data_reg(7 downto 2);
                    when others => data <= "000" & data_reg(7 downto 3);
                end case;
            elsif zero_baud_counter = '1' or state = RXU_IDLE then
                pre_wr <= '0';
            end if;
        end if;
    end process;

    o_data <= data;

    -- o_wr: an output strobe, true for one clock only
    strobe : process (i_clk, rst_n)
    begin
        if rst_n = '0' then
            wr <= '0';
        elsif rising_edge(i_clk) then
            if i_rx_reset = '1' then
                wr <= '0';
            elsif zero_baud_counter = '1' or state = RXU_IDLE then
                wr <= pre_wr;
            else
                wr <= '0';
            end if;
        end if;
    end process;

    o_wr <= wr;

    -- The baud counter: clocks_per_baud counts between baud intervals,
    -- restarted while waiting for a byte.
    baud : process (i_clk, rst_n)
    begin
        if rst_n = '0' then
            baud_counter <= unsigned(INITIAL_SETUP(23 downto 0)) - 1;
        elsif rising_edge(i_clk) then
            if i_rx_reset = '1' then
                baud_counter <= unsigned(INITIAL_SETUP(23 downto 0)) - 1;
            elsif zero_baud_counter = '1' then
                baud_counter <= clocks_per_baud - 1;
            elsif state = RXU_RESET_IDLE or state = RXU_BREAK or state = RXU_IDLE then
                baud_counter <= clocks_per_baud - 1;
            else
                baud_counter <= baud_counter - 1;
            end if;
        end if;
    end process;

    -- zero_baud_counter: (baud_counter == 0) precomputed on the clock before.
    -- The soft reset leaves it alone, as in the original.
    zero : process (i_clk, rst_n)
    begin
        if rst_n = '0' then
            zero_baud_counter <= '0';
        elsif rising_edge(i_clk) then
            if state = RXU_IDLE then
                zero_baud_counter <= '0';
            elsif baud_counter = 1 then
                zero_baud_counter <= '1';
            else
                zero_baud_counter <= '0';
            end if;
        end if;
    end process;

end architecture rtl;
