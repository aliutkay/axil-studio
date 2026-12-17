--------------------------------------------------------------------------------
-- Entity      : axiluart_v2
-- Standard    : VHDL-93
-- Translated  : from ips/uart/hdl/axiluart_v2.v. The 1:1 translation (proven
--               equal to the Verilog, tests/test_uart_vhdl.py) is ref/axiluart_v2.vhd.
--               Not translated: the FORMAL section and the USE_LITE_UART variant
--               (rxuartlite / txuartlite) of the Verilog original.
-- Reset       : docs/RESET_STANDARD.md (roadmap step 1.2), checked equal to ref/
--               after reset (bounded V3, vhdl/verif/reset_v3.py). S_AXI_ARESETN comes
--               from a reset bridge (RST-01) and is the asynchronous reset of
--               every control register here and the rst_n of every sub-module
--               (RST-09); RTS, a pin, resets to its idle level (RST-19). The RX and
--               TX resets written through the registers stay synchronous (RST-14).
--               Read data, read address and the TX FIFO write data are not reset
--               (RST-11). No initial values (RST-07).
--               Intended difference: S_AXI_ARESETN also resets the transmitter,
--               whose reset the original leaves unconnected, so a reset during a
--               character ends it and TX goes idle (roadmap step 1.2: line
--               outputs reset to their idle levels).
--
-- Original    : axiluart.v of wbuart32 (a full featured UART with simulator), v2:
--               i_tx_go / o_tx_active ports for the line adapter, per-byte and
--               sticky RX error flags, RX overflow flag, explicit setup reset.
-- Purpose     : An AXI4-Lite UART with FIFOs on both directions.
--
--   Registers (word addresses):
--   0 SETUP  [30] no flow control, [29:28] 8 - data bits, [27] two stop bits,
--            [26] parity, [25] fixed parity, [24] even / mark, [23:0] clocks per baud
--   1 FIFO   [31:16] TX FIFO status, [15:0] RX FIFO status (see ufifo)
--   2 RXREG  [14] byte frame error, [13] byte parity error (per byte),
--            [12] overflow (sticky), [11] break, [10] frame error (sticky),
--            [9] parity error (sticky), [8] RX FIFO empty, [7:0] data
--            write: [12] RX reset, [10] / [9] clear the sticky flags
--   3 TXREG  [15] CTS, [14:13] TX FIFO half / not full, [12] TX FIFO overflow,
--            [11] RX line, [10] TX line, [9] break, [8] busy, [7:0] last byte
--            write: [7:0] byte to send, [9] break, [12] TX reset
--
-- Creator     : Dan Gisselquist, Ph.D., Gisselquist Technology, LLC
--------------------------------------------------------------------------------
-- Copyright (C) 2020-2024, Gisselquist Technology, LLC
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

entity axiluart_v2 is
    generic (
        -- 4MB 8N1, when using 100MHz clock
        INITIAL_SETUP                 : std_logic_vector(30 downto 0) := std_logic_vector(to_unsigned(25, 31));
        -- The log (based two) of our FIFOs size. Maxes out at 10, representing
        -- a FIFO length of 1024.
        LGFLEN                        : positive := 4;
        -- Whether or not we use the RTS/CTS signaling. If present, we only
        -- start transmitting if CTS allows it.
        HARDWARE_FLOW_CONTROL_PRESENT : boolean  := true;
        -- Size of the AXI-lite bus: the data width is fixed at 32 bits, and
        -- there are only ever 4 configuration words.
        C_AXI_ADDR_WIDTH              : positive := 4;
        C_AXI_DATA_WIDTH              : positive := 32;
        OPT_SKIDBUFFER                : boolean  := false;
        OPT_LOWPOWER                  : boolean  := false
    );
    port (
        -- AXI-lite signaling
        S_AXI_ACLK        : in  std_logic;
        S_AXI_ARESETN     : in  std_logic;
        S_AXI_AWVALID     : in  std_logic;
        S_AXI_AWREADY     : out std_logic;
        S_AXI_AWADDR      : in  std_logic_vector(C_AXI_ADDR_WIDTH-1 downto 0);
        S_AXI_AWPROT      : in  std_logic_vector(2 downto 0);
        S_AXI_WVALID      : in  std_logic;
        S_AXI_WREADY      : out std_logic;
        S_AXI_WDATA       : in  std_logic_vector(C_AXI_DATA_WIDTH-1 downto 0);
        S_AXI_WSTRB       : in  std_logic_vector(C_AXI_DATA_WIDTH/8-1 downto 0);
        S_AXI_BVALID      : out std_logic;
        S_AXI_BREADY      : in  std_logic;
        S_AXI_BRESP       : out std_logic_vector(1 downto 0);
        S_AXI_ARVALID     : in  std_logic;
        S_AXI_ARREADY     : out std_logic;
        S_AXI_ARADDR      : in  std_logic_vector(C_AXI_ADDR_WIDTH-1 downto 0);
        S_AXI_ARPROT      : in  std_logic_vector(2 downto 0);
        S_AXI_RVALID      : out std_logic;
        S_AXI_RREADY      : in  std_logic;
        S_AXI_RDATA       : out std_logic_vector(C_AXI_DATA_WIDTH-1 downto 0);
        S_AXI_RRESP       : out std_logic_vector(1 downto 0);
        -- UART signals
        i_uart_rx         : in  std_logic;
        o_uart_tx         : out std_logic;
        -- CTS: the "clear-to-send" hardware flow control input
        i_cts_n           : in  std_logic;
        -- RTS (better named RTR, "ready to receive"): tells whether the
        -- receiving hardware is ready to accept another byte
        o_rts_n           : out std_logic;
        -- A series of outgoing interrupts to select from among
        o_uart_rx_int     : out std_logic;
        o_uart_tx_int     : out std_logic;
        o_uart_rxfifo_int : out std_logic;
        o_uart_txfifo_int : out std_logic;
        -- PHY adapter interface (uart_phy_adapter)
        i_tx_go           : in  std_logic;     -- 1: transmitter may start the next byte
        o_tx_active       : out std_logic      -- TX FIFO not empty or transmitter busy
    );
end entity axiluart_v2;

architecture rtl of axiluart_v2 is

    function clog2(n : positive) return natural is
        variable r : natural := 0;
    begin
        while 2**r < n loop
            r := r + 1;
        end loop;
        return r;
    end function;

    -- A simple/quick bounds check on the log FIFO length, to make sure it is
    -- within the bounds we can support with our current interface.
    function lcl_lgflen return positive is
    begin
        if LGFLEN > 10 then
            return 10;
        elsif LGFLEN < 2 then
            return 2;
        else
            return LGFLEN;
        end if;
    end function;

    function to_sl(b : boolean) return std_logic is
    begin
        if b then
            return '1';
        else
            return '0';
        end if;
    end function;

    constant LCLLGFLEN : positive := lcl_lgflen;
    constant ADDRLSB   : natural  := clog2(C_AXI_DATA_WIDTH) - 3;
    constant AW        : positive := C_AXI_ADDR_WIDTH - ADDRLSB;    -- word address width

    -- Register word addresses (UART_SETUP .. UART_TXREG in the Verilog original; VHDL names are not
    -- case sensitive, so these would clash with the uart_setup register)
    constant ADDR_SETUP : unsigned(1 downto 0) := "00";
    constant ADDR_FIFO  : unsigned(1 downto 0) := "01";
    constant ADDR_RXREG : unsigned(1 downto 0) := "10";
    constant ADDR_TXREG : unsigned(1 downto 0) := "11";

    -- Without hardware flow control, setup bit 30 (ignore flow control) is always set
    function setup_init return std_logic_vector is
        variable v : std_logic_vector(30 downto 0);
    begin
        v := INITIAL_SETUP;
        if not HARDWARE_FLOW_CONTROL_PRESENT then
            v(30) := '1';
        end if;
        return v;
    end function;

    constant SETUP_RESET : std_logic_vector(30 downto 0) := setup_init;

    -- A word with byte i taken from new_data where wstrb(i) is set, else from prior_data
    -- (all three arguments are "N downto 0" vectors)
    function apply_wstrb(prior_data, new_data, wstrb : std_logic_vector) return std_logic_vector is
        variable r : std_logic_vector(prior_data'length-1 downto 0) := prior_data;
    begin
        for k in wstrb'reverse_range loop
            if wstrb(k) = '1' then
                r(k*8+7 downto k*8) := new_data(k*8+7 downto k*8);
            end if;
        end loop;
        return r;
    end function;

    -- AXI-lite signaling
    signal axil_write_ready : std_logic;
    signal awskd_addr       : std_logic_vector(AW-1 downto 0);
    signal wskd_data        : std_logic_vector(C_AXI_DATA_WIDTH-1 downto 0);
    signal wskd_strb        : std_logic_vector(C_AXI_DATA_WIDTH/8-1 downto 0);
    signal axil_bvalid      : std_logic;
    signal axil_read_ready  : std_logic;
    signal arskd_addr       : std_logic_vector(AW-1 downto 0);
    signal axil_read_data   : std_logic_vector(C_AXI_DATA_WIDTH-1 downto 0);
    signal axil_read_valid  : std_logic;
    signal awready          : std_logic;
    signal wready           : std_logic;
    signal arready          : std_logic;

    -- Register logic
    signal uart_setup       : std_logic_vector(30 downto 0);
    signal new_setup        : std_logic_vector(31 downto 0);
    signal setup_wr         : std_logic_vector(30 downto 0);
    signal wr_setup         : boolean;     -- write to SETUP
    signal wr_rxreg         : boolean;     -- write to RXREG, byte 1
    signal wr_txreg         : boolean;     -- write to TXREG, byte 1

    -- Receiver
    signal rx_stb           : std_logic;
    signal rx_break         : std_logic;
    signal rx_perr          : std_logic;
    signal rx_ferr          : std_logic;
    signal ck_uart          : std_logic;
    signal rx_uart_data     : std_logic_vector(7 downto 0);
    signal rx_uart_reset    : std_logic;
    signal rx_reset         : std_logic;
    signal pend_perr        : std_logic;
    signal pend_ferr        : std_logic;
    signal byte_perr        : std_logic;
    signal byte_ferr        : std_logic;
    signal rxf_reset        : std_logic;
    signal rxf_wdata        : std_logic_vector(9 downto 0);
    signal rx_empty_n       : std_logic;
    signal rx_fifo_err      : std_logic;
    signal rxf_axil_data    : std_logic_vector(9 downto 0);    -- v2: { byte_ferr, byte_perr, data }
    signal rxf_status       : std_logic_vector(15 downto 0);
    signal rxf_axil_read    : std_logic;
    signal r_rx_perr        : std_logic;
    signal r_rx_ferr        : std_logic;
    signal r_rx_ovfl        : std_logic;
    signal rts_n            : std_logic;
    signal axil_rx_data     : std_logic_vector(31 downto 0);

    -- Transmitter
    signal tx_busy          : std_logic;
    signal uart_tx          : std_logic;
    signal tx_empty_n       : std_logic;
    signal txf_err          : std_logic;
    signal tx_break         : std_logic;
    signal r_tx_break       : std_logic;
    signal tx_data          : std_logic_vector(7 downto 0);
    signal txf_status       : std_logic_vector(15 downto 0);
    signal txf_axil_write   : std_logic;
    signal txf_axil_data    : std_logic_vector(7 downto 0);
    signal tx_uart_reset    : std_logic;
    signal txf_reset        : std_logic;
    signal txf_read         : std_logic;
    signal tx_start         : std_logic;
    signal cts_n            : std_logic;
    signal tx_busy_any      : std_logic;
    signal axil_tx_data     : std_logic_vector(31 downto 0);
    signal axil_fifo_data   : std_logic_vector(31 downto 0);

    -- Read return
    signal r_axil_addr      : std_logic_vector(AW-1 downto 0);
    signal r_preread        : std_logic;

begin

    assert C_AXI_DATA_WIDTH = 32 report "axiluart_v2: C_AXI_DATA_WIDTH must be 32" severity failure;

    ----------------------------------------------------------------------------
    -- AXI-lite signaling: write
    ----------------------------------------------------------------------------

    SKIDBUFFER_WRITE : if OPT_SKIDBUFFER generate
        signal awskd_valid : std_logic;
        signal wskd_valid  : std_logic;
        signal w_in        : std_logic_vector(C_AXI_DATA_WIDTH + C_AXI_DATA_WIDTH/8 - 1 downto 0);
        signal w_out       : std_logic_vector(C_AXI_DATA_WIDTH + C_AXI_DATA_WIDTH/8 - 1 downto 0);
    begin
        axilawskid : entity work.skidbuffer
            generic map (OPT_OUTREG => false, OPT_LOWPOWER => OPT_LOWPOWER, DW => AW)
            port map (i_clk => S_AXI_ACLK, rst_n => S_AXI_ARESETN,
                      i_valid => S_AXI_AWVALID, o_ready => awready,
                      i_data => S_AXI_AWADDR(C_AXI_ADDR_WIDTH-1 downto ADDRLSB),
                      o_valid => awskd_valid, i_ready => axil_write_ready,
                      o_data => awskd_addr);

        w_in <= S_AXI_WDATA & S_AXI_WSTRB;
        axilwskid : entity work.skidbuffer
            generic map (OPT_OUTREG => false, OPT_LOWPOWER => OPT_LOWPOWER,
                         DW => C_AXI_DATA_WIDTH + C_AXI_DATA_WIDTH/8)
            port map (i_clk => S_AXI_ACLK, rst_n => S_AXI_ARESETN,
                      i_valid => S_AXI_WVALID, o_ready => wready,
                      i_data => w_in,
                      o_valid => wskd_valid, i_ready => axil_write_ready,
                      o_data => w_out);
        wskd_data <= w_out(w_out'high downto C_AXI_DATA_WIDTH/8);
        wskd_strb <= w_out(C_AXI_DATA_WIDTH/8-1 downto 0);

        axil_write_ready <= awskd_valid and wskd_valid and (not axil_bvalid or S_AXI_BREADY);
    end generate;

    SIMPLE_WRITES : if not OPT_SKIDBUFFER generate
        signal axil_awready : std_logic;
    begin
        awready_reg : process (S_AXI_ACLK, S_AXI_ARESETN)
        begin
            if S_AXI_ARESETN = '0' then
                axil_awready <= '0';
            elsif rising_edge(S_AXI_ACLK) then
                axil_awready <= (not axil_awready)
                                and (S_AXI_AWVALID and S_AXI_WVALID)
                                and (not axil_bvalid or S_AXI_BREADY);
            end if;
        end process;

        awready <= axil_awready;
        wready  <= axil_awready;

        awskd_addr <= S_AXI_AWADDR(C_AXI_ADDR_WIDTH-1 downto ADDRLSB);
        wskd_data  <= S_AXI_WDATA;
        wskd_strb  <= S_AXI_WSTRB;

        axil_write_ready <= axil_awready;
    end generate;

    S_AXI_AWREADY <= awready;
    S_AXI_WREADY  <= wready;

    bresp : process (S_AXI_ACLK, S_AXI_ARESETN)
    begin
        if S_AXI_ARESETN = '0' then
            axil_bvalid <= '0';
        elsif rising_edge(S_AXI_ACLK) then
            if axil_write_ready = '1' then
                axil_bvalid <= '1';
            elsif S_AXI_BREADY = '1' then
                axil_bvalid <= '0';
            end if;
        end if;
    end process;

    S_AXI_BVALID <= axil_bvalid;
    S_AXI_BRESP  <= "00";

    ----------------------------------------------------------------------------
    -- AXI-lite signaling: read
    ----------------------------------------------------------------------------

    SKIDBUFFER_READ : if OPT_SKIDBUFFER generate
        signal arskd_valid : std_logic;
    begin
        axilarskid : entity work.skidbuffer
            generic map (OPT_OUTREG => false, OPT_LOWPOWER => OPT_LOWPOWER, DW => AW)
            port map (i_clk => S_AXI_ACLK, rst_n => S_AXI_ARESETN,
                      i_valid => S_AXI_ARVALID, o_ready => arready,
                      i_data => S_AXI_ARADDR(C_AXI_ADDR_WIDTH-1 downto ADDRLSB),
                      o_valid => arskd_valid, i_ready => axil_read_ready,
                      o_data => arskd_addr);

        -- High bandwidth reads
        axil_read_ready <= arskd_valid and (not r_preread or not axil_read_valid or S_AXI_RREADY);
    end generate;

    SIMPLE_READS : if not OPT_SKIDBUFFER generate
        signal axil_arready : std_logic;
    begin
        ar : process (S_AXI_ACLK, S_AXI_ARESETN)
        begin
            if S_AXI_ARESETN = '0' then
                axil_arready <= '1';
            elsif rising_edge(S_AXI_ACLK) then
                if S_AXI_ARVALID = '1' and axil_arready = '1' then
                    axil_arready <= '0';
                elsif axil_read_valid = '1' and S_AXI_RREADY = '1' then
                    axil_arready <= '1';
                end if;
            end if;
        end process;

        arskd_addr      <= S_AXI_ARADDR(C_AXI_ADDR_WIDTH-1 downto ADDRLSB);
        arready         <= axil_arready;
        axil_read_ready <= S_AXI_ARVALID and axil_arready;
    end generate;

    S_AXI_ARREADY <= arready;

    rvalid : process (S_AXI_ACLK, S_AXI_ARESETN)
    begin
        if S_AXI_ARESETN = '0' then
            axil_read_valid <= '0';
        elsif rising_edge(S_AXI_ACLK) then
            if r_preread = '1' then
                axil_read_valid <= '1';
            elsif S_AXI_RREADY = '1' then
                axil_read_valid <= '0';
            end if;
        end if;
    end process;

    S_AXI_RVALID <= axil_read_valid;
    S_AXI_RDATA  <= axil_read_data;
    S_AXI_RRESP  <= "00";

    ----------------------------------------------------------------------------
    -- AXI-lite register logic
    ----------------------------------------------------------------------------

    new_setup <= apply_wstrb('0' & uart_setup, wskd_data, wskd_strb);
    -- the value a SETUP write stores: bit 30 (ignore flow control) stays set without flow control
    setup_wr  <= ('1' & new_setup(29 downto 0)) when not HARDWARE_FLOW_CONTROL_PRESENT
                 else new_setup(30 downto 0);

    wr_setup <= axil_write_ready = '1' and unsigned(awskd_addr) = ADDR_SETUP;
    wr_rxreg <= axil_write_ready = '1' and unsigned(awskd_addr(1 downto 0)) = ADDR_RXREG and wskd_strb(1) = '1';
    wr_txreg <= axil_write_ready = '1' and unsigned(awskd_addr(1 downto 0)) = ADDR_TXREG and wskd_strb(1) = '1';

    -- The UART setup parameters: bits per byte, stop bits, parity, and baud
    -- rate are all captured within this uart_setup register.
    setup : process (S_AXI_ACLK, S_AXI_ARESETN)
    begin
        if S_AXI_ARESETN = '0' then
            -- v2: explicit reset, FPGAs without register initial values
            -- (e.g. PolarFire) otherwise start with a random setup word
            uart_setup <= SETUP_RESET;
        elsif rising_edge(S_AXI_ACLK) then
            if wr_setup then
                uart_setup <= setup_wr;
            end if;
        end if;
    end process;

    ----------------------------------------------------------------------------
    -- The UART receiver
    ----------------------------------------------------------------------------

    -- The full receiver produces a strobe, the data, a break value (true
    -- during a break condition), and parity / framing error flags.
    -- S_AXI_ARESETN reaches it through rst_n; rx_reset is the soft reset only.
    rx_reset <= rx_uart_reset;

    rx : entity work.rxuart
        generic map (INITIAL_SETUP => INITIAL_SETUP)
        port map (i_clk => S_AXI_ACLK, rst_n => S_AXI_ARESETN, i_rx_reset => rx_reset,
                  i_setup => uart_setup, i_uart_rx => i_uart_rx,
                  o_wr => rx_stb, o_data => rx_uart_data, o_break => rx_break,
                  o_parity_err => rx_perr, o_frame_err => rx_ferr, o_ck_uart => ck_uart);

    -- v2: per-byte error flags. rxuart reports parity / frame errors before
    -- (parity) or at (stop bit) the end of a frame, but may drop them again
    -- before its data strobe. Hold them until the strobe and store them in
    -- the FIFO next to the byte they belong to. A reset or break also clears
    -- these pending flags.
    pending_flags : process (S_AXI_ACLK, S_AXI_ARESETN)
    begin
        if S_AXI_ARESETN = '0' then
            pend_perr <= '0';
            pend_ferr <= '0';
        elsif rising_edge(S_AXI_ACLK) then
            if rx_break = '1' or rx_uart_reset = '1' or rx_stb = '1' then
                pend_perr <= '0';
                pend_ferr <= '0';
            else
                if rx_perr = '1' then
                    pend_perr <= '1';
                end if;
                if rx_ferr = '1' then
                    pend_ferr <= '1';
                end if;
            end if;
        end if;
    end process;

    byte_perr <= pend_perr or rx_perr;
    byte_ferr <= pend_ferr or rx_ferr;

    -- The receive FIFO is cleared upon any reset: a UART break condition on
    -- the line, the receiver in reset, or an external reset (S_AXI_ARESETN,
    -- through rst_n).
    rxf_reset <= rx_break or rx_uart_reset;
    rxf_wdata <= byte_ferr & byte_perr & rx_uart_data;

    rxfifo : entity work.ufifo
        generic map (BW => 10, LGFLEN => LCLLGFLEN, RXFIFO => true)
        port map (i_clk => S_AXI_ACLK, rst_n => S_AXI_ARESETN, i_flush => rxf_reset,
                  i_wr => rx_stb, i_data => rxf_wdata, o_empty_n => rx_empty_n,
                  i_rd => rxf_axil_read, o_data => rxf_axil_data,
                  o_status => rxf_status, o_err => rx_fifo_err);

    o_uart_rxfifo_int <= rxf_status(1);
    -- The receive FIFO is non-empty: this should wake up the CPU
    o_uart_rx_int     <= rxf_status(0);

    -- RTS: true any time the FIFO has fewer than N-2 items in it. (At N-1 we
    -- would already be too full to receive a character the other end might
    -- have started.) RTS drives a pin: asserted (ready, its idle level) during
    -- reset (RST-19), which is also what the FIFO reset gives on the next clock.
    rts : process (S_AXI_ACLK, S_AXI_ARESETN)
    begin
        if S_AXI_ARESETN = '0' then
            rts_n <= '0';
        elsif rising_edge(S_AXI_ACLK) then
            if HARDWARE_FLOW_CONTROL_PRESENT and uart_setup(30) = '0'
               and unsigned(rxf_status(LCLLGFLEN+1 downto 2)) > to_unsigned(2**LCLLGFLEN - 3, LCLLGFLEN) then
                rts_n <= '1';
            else
                rts_n <= '0';
            end if;
        end if;
    end process;

    o_rts_n <= rts_n;

    -- A bus read of RXREG reads the receive FIFO; its output comes one clock
    -- later.
    rx_read : process (S_AXI_ACLK, S_AXI_ARESETN)
    begin
        if S_AXI_ARESETN = '0' then
            rxf_axil_read <= '0';
        elsif rising_edge(S_AXI_ACLK) then
            if axil_read_ready = '1' and unsigned(arskd_addr(1 downto 0)) = ADDR_RXREG then
                rxf_axil_read <= '1';
            else
                rxf_axil_read <= '0';
            end if;
        end if;
    end process;

    -- Sticky parity and frame errors, held until the bus clears them
    sticky : process (S_AXI_ACLK, S_AXI_ARESETN)
    begin
        if S_AXI_ARESETN = '0' then
            r_rx_perr <= '0';
            r_rx_ferr <= '0';
        elsif rising_edge(S_AXI_ACLK) then
            if rx_uart_reset = '1' or rx_break = '1' then
                -- Clear the error
                r_rx_perr <= '0';
                r_rx_ferr <= '0';
            elsif wr_rxreg then
                -- Reset the error lines if a '1' is ever written to them,
                -- otherwise leave them alone.
                r_rx_perr <= r_rx_perr and not wskd_data(9);
                r_rx_ferr <= r_rx_ferr and not wskd_data(10);
            else
                -- v2: capture parity and framing errors whenever rxuart flags
                -- them (it may clear them again before its data strobe).
                if rx_perr = '1' then
                    r_rx_perr <= '1';
                end if;
                if rx_ferr = '1' then
                    r_rx_ferr <= '1';
                end if;
            end if;
        end if;
    end process;

    -- Sticky RX FIFO overflow flag, cleared by an RX reset
    overflow : process (S_AXI_ACLK, S_AXI_ARESETN)
    begin
        if S_AXI_ARESETN = '0' then
            r_rx_ovfl <= '0';
        elsif rising_edge(S_AXI_ACLK) then
            if rx_uart_reset = '1' then
                r_rx_ovfl <= '0';
            elsif rx_fifo_err = '1' then
                r_rx_ovfl <= '1';
            end if;
        end if;
    end process;

    -- The receiver reset: always on a master reset or a full-word SETUP write;
    -- a write of RXREG with bit 12 set
    rx_reset_ff : process (S_AXI_ACLK, S_AXI_ARESETN)
    begin
        if S_AXI_ARESETN = '0' then
            rx_uart_reset <= '1';
        elsif rising_edge(S_AXI_ACLK) then
            if axil_write_ready = '1' and unsigned(awskd_addr(1 downto 0)) = ADDR_SETUP
               and wskd_strb = (wskd_strb'range => '1') then
                rx_uart_reset <= '1';
            elsif wr_rxreg then
                rx_uart_reset <= wskd_data(12);
            else
                rx_uart_reset <= '0';
            end if;
        end if;
    end process;

    -- [14] byte frame error  [13] byte parity error  (v2, per byte)
    -- [12] overflow (sticky)  [11] break  [10] frame error (sticky)
    -- [9] parity error (sticky)  [8] RX FIFO empty  [7:0] data
    axil_rx_data <= x"0000" & '0' & (rxf_axil_data(9 downto 8) and (rx_empty_n & rx_empty_n))
                    & r_rx_ovfl & rx_break & r_rx_ferr & r_rx_perr & (not rx_empty_n)
                    & rxf_axil_data(7 downto 0);

    ----------------------------------------------------------------------------
    -- The UART transmitter: bus -> FIFO -> txuart_v2
    ----------------------------------------------------------------------------

    -- A write of TXREG byte 0 writes the transmit FIFO on the next clock
    tx_write : process (S_AXI_ACLK, S_AXI_ARESETN)
    begin
        if S_AXI_ARESETN = '0' then
            txf_axil_write <= '0';
        elsif rising_edge(S_AXI_ACLK) then
            if axil_write_ready = '1' and unsigned(awskd_addr) = ADDR_TXREG and wskd_strb(0) = '1' then
                txf_axil_write <= '1';
            else
                txf_axil_write <= '0';
            end if;
        end if;
    end process;

    -- The byte that goes with it: datapath, not reset (RST-11), so in its own
    -- process (RST-12)
    tx_wdata : process (S_AXI_ACLK)
    begin
        if rising_edge(S_AXI_ACLK) then
            txf_axil_data <= wskd_data(7 downto 0);
        end if;
    end process;

    -- The transmit FIFO is reset on any request for a break; it is read any
    -- time the transmitter is idle and the line adapter lets it start.
    txf_reset <= tx_break or tx_uart_reset;
    tx_start  <= tx_empty_n and i_tx_go;
    txf_read  <= (not tx_busy) and tx_start;

    txfifo : entity work.ufifo
        generic map (BW => 8, LGFLEN => LGFLEN, RXFIFO => false)
        port map (i_clk => S_AXI_ACLK, rst_n => S_AXI_ARESETN, i_flush => txf_reset,
                  i_wr => txf_axil_write, i_data => txf_axil_data, o_empty_n => tx_empty_n,
                  i_rd => txf_read, o_data => tx_data,
                  o_status => txf_status, o_err => txf_err);

    -- At least one open position in the FIFO
    o_uart_tx_int     <= txf_status(0);
    -- The FIFO is less than half full
    o_uart_txfifo_int <= txf_status(1);
    o_tx_active       <= tx_empty_n or tx_busy;

    -- Break logic: a TXREG write with bit 9 set holds the line low; writing a
    -- byte without it ends the break.
    tx_break_ff : process (S_AXI_ACLK, S_AXI_ARESETN)
    begin
        if S_AXI_ARESETN = '0' then
            r_tx_break <= '0';
        elsif rising_edge(S_AXI_ACLK) then
            if wr_txreg then
                r_tx_break <= wskd_data(9);
            end if;
        end if;
    end process;

    tx_break <= r_tx_break;

    -- TX reset: on a master reset or a SETUP write; a write of TXREG with
    -- bit 12 set
    tx_reset_ff : process (S_AXI_ACLK, S_AXI_ARESETN)
    begin
        if S_AXI_ARESETN = '0' then
            tx_uart_reset <= '1';
        elsif rising_edge(S_AXI_ACLK) then
            if wr_setup then
                tx_uart_reset <= '1';
            elsif wr_txreg then
                tx_uart_reset <= wskd_data(12);
            else
                tx_uart_reset <= '0';
            end if;
        end if;
    end process;

    cts_n <= to_sl(HARDWARE_FLOW_CONTROL_PRESENT) and i_cts_n;

    -- The UART transmitter itself: it reads the FIFO whenever there is a byte
    -- and it is idle. S_AXI_ARESETN resets it (the original leaves its reset
    -- unconnected, see the header); it has no soft reset.
    tx : entity work.txuart_v2
        generic map (INITIAL_SETUP => INITIAL_SETUP)
        port map (i_clk => S_AXI_ACLK, rst_n => S_AXI_ARESETN, i_setup => uart_setup,
                  i_break => r_tx_break, i_wr => tx_start, i_data => tx_data,
                  i_cts_n => cts_n, o_uart_tx => uart_tx, o_busy => tx_busy);

    o_uart_tx <= uart_tx;

    -- TXREG read: transmit FIFO status, the line levels, the break setting and
    -- whether we are actively transmitting. No side effects.
    tx_busy_any  <= tx_busy or txf_status(0);
    axil_tx_data <= x"0000" & i_cts_n & txf_status(1 downto 0) & txf_err
                    & ck_uart & uart_tx & tx_break & tx_busy_any
                    & (txf_axil_data and (7 downto 0 => tx_busy_any));

    -- FIFO register: both 16 bit FIFO status words
    axil_fifo_data <= txf_status & rxf_status;

    ----------------------------------------------------------------------------
    -- Final read register: reads take two clocks
    ----------------------------------------------------------------------------

    preread : process (S_AXI_ACLK, S_AXI_ARESETN)
    begin
        if S_AXI_ARESETN = '0' then
            r_preread <= '0';
        elsif rising_edge(S_AXI_ACLK) then
            if axil_read_ready = '1' then
                r_preread <= '1';
            elsif axil_read_valid = '0' or S_AXI_RREADY = '1' then
                r_preread <= '0';
            end if;
        end if;
    end process;

    -- Read address and read data: datapath, not reset (RST-11)
    read_addr : process (S_AXI_ACLK)
    begin
        if rising_edge(S_AXI_ACLK) then
            if axil_read_ready = '1' then
                r_axil_addr <= arskd_addr;
            end if;
        end if;
    end process;

    -- The return data only matters while S_AXI_RVALID is high
    read_data : process (S_AXI_ACLK)
    begin
        if rising_edge(S_AXI_ACLK) then
            if axil_read_valid = '0' or S_AXI_RREADY = '1' then
                if unsigned(r_axil_addr) = ADDR_SETUP then
                    axil_read_data <= '0' & uart_setup;
                elsif unsigned(r_axil_addr) = ADDR_FIFO then
                    axil_read_data <= axil_fifo_data;
                elsif unsigned(r_axil_addr) = ADDR_RXREG then
                    axil_read_data <= axil_rx_data;
                elsif unsigned(r_axil_addr) = ADDR_TXREG then
                    axil_read_data <= axil_tx_data;
                end if;

                if OPT_LOWPOWER and r_preread = '0' then
                    axil_read_data <= (others => '0');
                end if;
            end if;
        end if;
    end process;

end architecture rtl;
