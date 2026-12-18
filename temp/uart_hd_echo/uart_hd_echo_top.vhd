--------------------------------------------------------------------------------
-- Entity      : uart_hd_echo_top
-- Standard    : VHDL-93
-- Description : Half-duplex store-and-echo example around the AXIL Studio UART
--               IP (axiluart_phy). Runs on its own: only a clock and a board
--               reset, no start / stop input.
--
--               1. Receive: incoming bytes collect in the IP's RX FIFO. A small
--                  AXI4-Lite master polls the FIFO register (0x04).
--               2. Echo delay: a counter restarts on every new byte; when
--                  ECHO_DELAY_MS milliseconds pass after the last byte, the
--                  packet is over. The counter is a 1 ms prescaler
--                  (CLK_FREQ_HZ / 1000 clocks) and a millisecond counter, so
--                  long delays need no wide counter.
--               3. Echo: every byte is read from RXREG (0x08) and written to
--                  TXREG (0x0C). The PHY runs 2-wire half duplex (DEF_CTRL
--                  0xC6: TX_EN, RX_EN, HALF, DE while transmitting), so the
--                  receiver is off while DE is high.
--               4. Wait until the PHY stops driving (PHY_STATUS 0x18 bit 8,
--                  after the DE tail), then receive again.
--
--               A packet holds at most 2**LGFLEN bytes (RX FIFO depth). The TX
--               FIFO has the same depth, so the echo never waits for room.
-- Reset       : docs/RESET_STANDARD.md. i_rst_n (board reset, active low) goes
--               through a reset bridge (RST-01, RST-02, RST-03); the bridged
--               rst_n is S_AXI_ARESETN of the IP and the asynchronous reset of
--               the master. AXI VALID outputs are low in reset (RST-21). No
--               initial values (RST-07).
-- Dependencies: hdl/vhdl/common/reset_bridge.vhd, hdl/vhdl/common/skidbuffer.vhd,
--               ips/uart/vhdl/{ufifo,rxuart,txuart_v2,axiluart_v2,
--               uart_phy_adapter,axiluart_phy}.vhd
--------------------------------------------------------------------------------
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

entity uart_hd_echo_top is
    generic (
        CLK_FREQ_HZ   : integer range 1000000 to 500000000 := 50000000; -- i_clk frequency
        BAUD_RATE     : integer range 300 to 10000000 := 115200;        -- 8N1
        LGFLEN        : integer range 2 to 10 := 8;              -- RX / TX FIFO depth 2**LGFLEN = max packet
        ECHO_DELAY_MS : integer range 1 to 100000 := 1000;       -- echo starts this long after the last byte
        DEF_TIMING    : std_logic_vector(31 downto 0) := x"00FA0032" -- DE TAIL=250, LEAD=50 clocks
    );
    port (
        i_clk   : in  std_logic;
        i_rst_n : in  std_logic;    -- board reset, active low, asynchronous
        i_rxd   : in  std_logic;    -- transceiver RO
        o_txd   : out std_logic;    -- transceiver DI
        o_de    : out std_logic;    -- transceiver DE
        o_re_n  : out std_logic     -- transceiver /RE
    );
end entity uart_hd_echo_top;

architecture rtl of uart_hd_echo_top is

    constant C_CPB       : integer := (CLK_FREQ_HZ + BAUD_RATE / 2) / BAUD_RATE;  -- clocks per baud
    constant C_SETUP     : std_logic_vector(30 downto 0) := std_logic_vector(to_unsigned(C_CPB, 31)); -- 8N1
    constant C_MS_CLKS   : integer := CLK_FREQ_HZ / 1000;                         -- clocks per millisecond
    constant C_DEF_CTRL  : std_logic_vector(31 downto 0) := x"000000C6";

    constant A_FIFO      : std_logic_vector(4 downto 0) := "00100";
    constant A_RXREG     : std_logic_vector(4 downto 0) := "01000";
    constant A_TXREG     : std_logic_vector(4 downto 0) := "01100";
    constant A_PHYSTAT   : std_logic_vector(4 downto 0) := "11000";

    type t_state is (S_POLL, S_POLL_WAIT, S_RX_RD, S_RX_WAIT, S_TX_WR, S_TX_WAIT,
                     S_DRV_RD, S_DRV_WAIT);

    signal rst_n     : std_logic;

    -- AXI4-Lite master
    signal awvalid   : std_logic;
    signal awready   : std_logic;
    signal awaddr    : std_logic_vector(4 downto 0);
    signal wvalid    : std_logic;
    signal wready    : std_logic;
    signal wdata     : std_logic_vector(31 downto 0);
    signal bvalid    : std_logic;
    signal arvalid   : std_logic;
    signal arready   : std_logic;
    signal araddr    : std_logic_vector(4 downto 0);
    signal rvalid    : std_logic;
    signal rdata     : std_logic_vector(31 downto 0);

    signal state     : t_state;
    signal last_fill : std_logic_vector(9 downto 0);
    signal tick_cnt  : integer range 0 to C_MS_CLKS - 1;   -- 1 ms prescaler
    signal ms_cnt    : integer range 0 to ECHO_DELAY_MS;   -- milliseconds since the last byte
    signal drv_seen  : std_logic;
    signal rx_fill   : std_logic_vector(9 downto 0);

begin

    assert C_CPB >= 16 and C_CPB < 2**24
        report "CLK_FREQ_HZ / BAUD_RATE must be 16 .. 2**24-1" severity failure;

    u_rst : entity work.reset_bridge
        generic map (DEPTH => 3)
        port map (clk => i_clk, arst_n => i_rst_n, rst_n => rst_n);

    u_uart : entity work.axiluart_phy
        generic map (
            INITIAL_SETUP => C_SETUP,
            LGFLEN        => LGFLEN,
            HAS_TX        => true,
            HAS_RX        => true,
            HAS_DE        => true,
            HAS_RE        => true,
            HAS_FLOW      => false,
            DEF_CTRL      => C_DEF_CTRL,
            DEF_TIMING    => DEF_TIMING)
        port map (
            S_AXI_ACLK        => i_clk,
            S_AXI_ARESETN     => rst_n,
            S_AXI_AWVALID     => awvalid,
            S_AXI_AWREADY     => awready,
            S_AXI_AWADDR      => awaddr,
            S_AXI_AWPROT      => "000",
            S_AXI_WVALID      => wvalid,
            S_AXI_WREADY      => wready,
            S_AXI_WDATA       => wdata,
            S_AXI_WSTRB       => "1111",
            S_AXI_BVALID      => bvalid,
            S_AXI_BREADY      => '1',
            S_AXI_BRESP       => open,
            S_AXI_ARVALID     => arvalid,
            S_AXI_ARREADY     => arready,
            S_AXI_ARADDR      => araddr,
            S_AXI_ARPROT      => "000",
            S_AXI_RVALID      => rvalid,
            S_AXI_RREADY      => '1',
            S_AXI_RDATA       => rdata,
            S_AXI_RRESP       => open,
            o_txd             => o_txd,
            i_rxd             => i_rxd,
            o_de              => o_de,
            o_re_n            => o_re_n,
            o_rts_n           => open,
            i_cts_n           => '0',
            o_uart_rx_int     => open,
            o_uart_tx_int     => open,
            o_uart_rxfifo_int => open,
            o_uart_txfifo_int => open);

    -- FIFO register [11:2]: RX FIFO fill (bytes waiting)
    rx_fill <= rdata(11 downto 2);

    -- Control: FSM, AXI VALIDs, address, write data, echo delay counter (RST-09, RST-12, RST-21)
    ctrl_proc : process (i_clk, rst_n)
    begin
        if rst_n = '0' then
            state     <= S_POLL;
            awvalid   <= '0';
            awaddr    <= (others => '0');
            wvalid    <= '0';
            wdata     <= (others => '0');
            arvalid   <= '0';
            araddr    <= (others => '0');
            last_fill <= (others => '0');
            tick_cnt  <= 0;
            ms_cnt    <= 0;
            drv_seen  <= '0';
        elsif rising_edge(i_clk) then
            if arvalid = '1' and arready = '1' then
                arvalid <= '0';
            end if;
            if awvalid = '1' and awready = '1' then
                awvalid <= '0';
            end if;
            if wvalid = '1' and wready = '1' then
                wvalid <= '0';
            end if;

            -- echo delay: counts milliseconds while bytes wait in the RX FIFO
            if unsigned(last_fill) /= 0 and ms_cnt /= ECHO_DELAY_MS then
                if tick_cnt = C_MS_CLKS - 1 then
                    tick_cnt <= 0;
                    ms_cnt   <= ms_cnt + 1;
                else
                    tick_cnt <= tick_cnt + 1;
                end if;
            end if;

            case state is
                -- 1. receive: poll the RX fill
                when S_POLL =>
                    arvalid <= '1';
                    araddr  <= A_FIFO;
                    state   <= S_POLL_WAIT;

                when S_POLL_WAIT =>
                    if rvalid = '1' then
                        if rx_fill /= last_fill or unsigned(rx_fill) = 0 then
                            tick_cnt <= 0;           -- new byte: restart the delay
                            ms_cnt   <= 0;
                            state    <= S_POLL;
                        elsif ms_cnt = ECHO_DELAY_MS then
                            state    <= S_RX_RD;     -- 2. delay over: echo
                        else
                            state    <= S_POLL;
                        end if;
                        last_fill <= rx_fill;
                    end if;

                -- 3. echo: RXREG -> TXREG until the RX FIFO is empty
                when S_RX_RD =>
                    arvalid <= '1';
                    araddr  <= A_RXREG;
                    state   <= S_RX_WAIT;

                when S_RX_WAIT =>
                    if rvalid = '1' then
                        if rdata(8) = '1' then      -- RXREG [8]: empty
                            drv_seen <= '0';
                            state    <= S_DRV_RD;
                        else
                            wdata <= x"000000" & rdata(7 downto 0);
                            state <= S_TX_WR;
                        end if;
                    end if;

                when S_TX_WR =>
                    awvalid <= '1';
                    wvalid  <= '1';
                    awaddr  <= A_TXREG;
                    state   <= S_TX_WAIT;

                when S_TX_WAIT =>
                    if bvalid = '1' then
                        state <= S_RX_RD;
                    end if;

                -- 4. wait for the PHY to start and stop driving (DE tail included)
                when S_DRV_RD =>
                    arvalid <= '1';
                    araddr  <= A_PHYSTAT;
                    state   <= S_DRV_WAIT;

                when S_DRV_WAIT =>
                    if rvalid = '1' then
                        if rdata(8) = '1' then
                            drv_seen <= '1';
                            state    <= S_DRV_RD;
                        elsif drv_seen = '1' then
                            last_fill <= (others => '0');
                            tick_cnt  <= 0;
                            ms_cnt    <= 0;
                            state     <= S_POLL;
                        else
                            state    <= S_DRV_RD;
                        end if;
                    end if;
            end case;
        end if;
    end process ctrl_proc;

end architecture rtl;
