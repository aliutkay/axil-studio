--------------------------------------------------------------------------------
-- Entity      : ufifo
-- Standard    : VHDL-93
-- Translated  : from hdl/v2005/wbuart32/ufifo.v. The 1:1 translation (proven
--               equal to the Verilog, tests/test_uart_vhdl.py) is ref/ufifo.vhd.
--               The FORMAL section of the Verilog original is not translated.
-- Reset       : docs/RESET_STANDARD.md (roadmap step 1.2), checked equal to ref/
--               after reset (bounded V3, vhdl/verif/reset_v3.py). rst_n (added port)
--               resets the pointers, the overflow / underflow flags, the output
--               source select and the fill asynchronously to their i_reset values
--               (RST-09); i_flush (renamed from i_reset) stays the synchronous
--               FIFO flush (RST-14). The memory is not reset (RST-10), nor are
--               r_data and last_write, read only while o_empty_n is set (RST-11).
--               No initial values (RST-07).
--
-- Original    : ufifo.v of wbuart32 (a full featured UART with simulator)
-- Purpose     : A synchronous data FIFO, designed for supporting the UART.
--               The memory is written and read on the clock (distributed RAM).
--               o_status: [15:12] LGFLEN, [11:2] fill (receive FIFO: values to
--               read; transmit FIFO: free places), [1] half full, [0] a read
--               (receive FIFO) or a write (transmit FIFO) will succeed.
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

entity ufifo is
    generic (
        BW     : positive := 8;         -- Byte/data width
        LGFLEN : positive := 4;         -- log2 of the FIFO depth (1 .. 10)
        RXFIFO : boolean  := true       -- receive FIFO (fill = values to read) or transmit FIFO
    );
    port (
        i_clk     : in  std_logic;
        rst_n     : in  std_logic;      -- asynchronous reset, active low
        i_flush   : in  std_logic;      -- synchronous FIFO flush
        i_wr      : in  std_logic;
        i_data    : in  std_logic_vector(BW-1 downto 0);
        o_empty_n : out std_logic;      -- True if something is in FIFO
        i_rd      : in  std_logic;
        o_data    : out std_logic_vector(BW-1 downto 0);
        o_status  : out std_logic_vector(15 downto 0);
        o_err     : out std_logic
    );
end entity ufifo;

architecture rtl of ufifo is

    constant FLEN : positive := 2**LGFLEN;

    type mem_t is array (0 to FLEN-1) of std_logic_vector(BW-1 downto 0);
    signal fifo : mem_t;

    signal r_data           : std_logic_vector(BW-1 downto 0);
    signal last_write       : std_logic_vector(BW-1 downto 0);
    signal wr_addr          : unsigned(LGFLEN-1 downto 0);
    signal rd_addr          : unsigned(LGFLEN-1 downto 0);
    signal r_next           : unsigned(LGFLEN-1 downto 0);
    signal will_overflow    : std_logic;
    signal will_underflow   : std_logic;
    signal osrc             : std_logic;
    -- receive FIFO: values to read (0 when empty); transmit FIFO: free places,
    -- all ones when empty (one more than fit)
    signal r_fill           : unsigned(LGFLEN-1 downto 0);

    signal w_waddr_plus_one : unsigned(LGFLEN-1 downto 0);
    signal w_waddr_plus_two : unsigned(LGFLEN-1 downto 0);
    signal w_write          : std_logic;
    signal w_read           : std_logic;
    signal w_fill           : std_logic_vector(9 downto 0);
    signal empty_n          : std_logic;
    signal bypass           : std_logic;

begin

    empty_n <= not will_underflow;
    w_write <= i_wr and (not will_overflow or i_rd);
    w_read  <= i_rd and empty_n;

    w_waddr_plus_two <= wr_addr + 2;
    w_waddr_plus_one <= wr_addr + 1;

    ----------------------------------------------------------------------------
    -- Write half
    ----------------------------------------------------------------------------

    overflow : process (i_clk, rst_n)
    begin
        if rst_n = '0' then
            will_overflow <= '0';
        elsif rising_edge(i_clk) then
            if i_flush = '1' then
                will_overflow <= '0';
            elsif i_rd = '1' then
                will_overflow <= will_overflow and i_wr;
            elsif w_write = '1' then
                if w_waddr_plus_two = rd_addr then
                    will_overflow <= '1';
                end if;
            elsif w_waddr_plus_one = rd_addr then
                will_overflow <= '1';
            end if;
        end if;
    end process;

    write_addr : process (i_clk, rst_n)
    begin
        if rst_n = '0' then
            wr_addr <= (others => '0');
        elsif rising_edge(i_clk) then
            if i_flush = '1' then
                wr_addr <= (others => '0');
            elsif w_write = '1' then
                wr_addr <= w_waddr_plus_one;
            end if;
        end if;
    end process;

    -- Write to the FIFO: our new value regardless--on overflow or not.
    -- Memory contents are not reset (RST-10).
    mem_write : process (i_clk)
    begin
        if rising_edge(i_clk) then
            if w_write = '1' then
                fifo(to_integer(wr_addr)) <= i_data;
            end if;
        end if;
    end process;

    ----------------------------------------------------------------------------
    -- Read half
    --   Following a read, the next sample will be available on the next clock
    --   Clock  ReadCMD  ReadAddr  Output
    --   0      0        0         fifo[0]
    --   1      1        0         fifo[0]
    --   2      0        1         fifo[1]
    --   3      0        1         fifo[1]
    --   4      1        1         fifo[1]
    --   5      1        2         fifo[2]
    --   6      0        3         fifo[3]
    --   7      0        3         fifo[3]
    ----------------------------------------------------------------------------

    underflow : process (i_clk, rst_n)
    begin
        if rst_n = '0' then
            will_underflow <= '1';
        elsif rising_edge(i_clk) then
            if i_flush = '1' then
                will_underflow <= '1';
            elsif i_wr = '1' then
                will_underflow <= '0';
            elsif w_read = '1' then
                if r_next = wr_addr then
                    will_underflow <= '1';
                end if;
            end if;
        end if;
    end process;

    -- rd_addr, r_next
    -- Underflow errors are not reported (they are caught elsewhere in the
    -- system); overflow is.
    read_addr : process (i_clk, rst_n)
    begin
        if rst_n = '0' then
            rd_addr <= (others => '0');
            r_next  <= to_unsigned(1, LGFLEN);
        elsif rising_edge(i_clk) then
            if i_flush = '1' then
                rd_addr <= (others => '0');
                r_next  <= to_unsigned(1, LGFLEN);
            elsif w_read = '1' then
                rd_addr <= rd_addr + 1;
                r_next  <= rd_addr + 2;
            end if;
        end if;
    end process;

    -- Read from the FIFO (RAM output register, not reset: RST-11)
    mem_read : process (i_clk)
    begin
        if rising_edge(i_clk) then
            if w_read = '1' then
                r_data <= fifo(to_integer(r_next));
            end if;
        end if;
    end process;

    -- last_write, osrc -- bypass the memory read when the value just written
    -- is the next one out
    bypass <= '1' when i_wr = '1' and (empty_n = '0' or (w_read = '1' and r_next = wr_addr)) else '0';

    -- datapath, not reset (RST-11)
    last : process (i_clk)
    begin
        if rising_edge(i_clk) then
            if bypass = '1' then
                last_write <= i_data;
            end if;
        end if;
    end process;

    source : process (i_clk, rst_n)
    begin
        if rst_n = '0' then
            osrc <= '0';
        elsif rising_edge(i_clk) then
            if i_flush = '1' then
                osrc <= '0';
            elsif bypass = '1' then
                osrc <= '1';
            elsif i_rd = '1' then
                osrc <= '0';
            end if;
        end if;
    end process;

    o_data <= last_write when osrc = '1' else r_data;

    ----------------------------------------------------------------------------
    -- Status signals and flags
    ----------------------------------------------------------------------------

    -- r_fill
    -- A receive FIFO counts the values yet to be read, a transmit FIFO the
    -- empty places that can still be filled.
    rx_fill : if RXFIFO generate
        fill : process (i_clk, rst_n)
        begin
            if rst_n = '0' then
                r_fill <= (others => '0');
            elsif rising_edge(i_clk) then
                if i_flush = '1' then
                    r_fill <= (others => '0');
                elsif w_write = '0' and w_read = '1' then
                    r_fill <= r_fill - 1;
                elsif w_write = '1' and w_read = '0' then
                    r_fill <= r_fill + 1;
                end if;
            end if;
        end process;
    end generate;

    tx_fill : if not RXFIFO generate
        fill : process (i_clk, rst_n)
        begin
            if rst_n = '0' then
                r_fill <= (others => '1');
            elsif rising_edge(i_clk) then
                if i_flush = '1' then
                    r_fill <= (others => '1');
                elsif w_write = '0' and w_read = '1' then
                    r_fill <= r_fill + 1;
                elsif w_write = '1' and w_read = '0' then
                    r_fill <= r_fill - 1;
                end if;
            end if;
        end process;
    end generate;

    -- o_err -- Flag any overflows
    o_err <= i_wr and not w_write;

    w_fill_bits : process (r_fill)
    begin
        w_fill <= (others => '0');
        w_fill(LGFLEN-1 downto 0) <= std_logic_vector(r_fill);
    end process;

    -- o_status
    --   [15:12] LGFLEN: the FIFO holds 2^LGFLEN values
    --   [11:2]  the fill
    --   [1]     half a FIFO length can be read (receive) or written (transmit)
    --   [0]     at least one read (receive) or write (transmit) will succeed
    o_status(15 downto 12) <= std_logic_vector(to_unsigned(LGFLEN, 4));
    o_status(11 downto 2)  <= w_fill;
    o_status(1)            <= r_fill(LGFLEN-1);
    o_status(0)            <= not will_underflow when RXFIFO else not will_overflow;

    o_empty_n <= empty_n;

end architecture rtl;
