--------------------------------------------------------------------------------
-- Entity      : axiluart_phy
-- Standard    : VHDL-93
-- Translated  : from ips/uart/hdl/axiluart_phy.v. The 1:1 translation (proven
--               equal to the Verilog, tests/test_uart_vhdl.py) is ref/axiluart_phy.vhd.
-- Reset       : docs/RESET_STANDARD.md (roadmap step 1.2), checked equal to ref/
--               after reset (bounded V3, vhdl/verif/reset_v3.py). S_AXI_ARESETN comes
--               from a reset bridge (RST-01) and is the asynchronous reset of the
--               bus split and the rst_n of the line adapter; axiluart_v2 takes it
--               directly (see there for the one intended difference, the
--               transmitter). The PHY read data is not reset (RST-11). No initial
--               values (RST-07).
-- Description : AXI4-Lite UART with configurable line interface.
--               0x00-0x0C : ZipCPU axiluart (SETUP, FIFO, RXREG, TXREG)
--               0x10      : PHY_CTRL    (see uart_phy_adapter.vhd)
--               0x14      : PHY_TIMING
--               0x18      : PHY_STATUS  (bit 12 write-one-to-clear)
--               0x1C      : reserved, reads 0
-- Dependencies: axiluart_v2.vhd (i_tx_go, o_tx_active, sticky RX flags),
--               uart_phy_adapter.vhd, rxuart.vhd, txuart_v2.vhd, ufifo.vhd,
--               hdl/vhdl/common/skidbuffer.vhd
--------------------------------------------------------------------------------
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

entity axiluart_phy is
    generic (
        INITIAL_SETUP : std_logic_vector(30 downto 0) := std_logic_vector(to_unsigned(434, 31));  -- [23:0] = ACLK / baud
        LGFLEN        : integer range 2 to 10 := 4;                   -- log2 FIFO depth (4 .. 1024)
        HAS_TX        : boolean  := true;
        HAS_RX        : boolean  := true;
        HAS_DE        : boolean  := true;
        HAS_RE        : boolean  := true;
        HAS_FLOW      : boolean  := false;                            -- RTS/CTS pins present
        DEF_CTRL      : std_logic_vector(31 downto 0) := x"000000C2";
        DEF_TIMING    : std_logic_vector(31 downto 0) := x"00FA0032"
    );
    port (
        S_AXI_ACLK        : in  std_logic;
        S_AXI_ARESETN     : in  std_logic;

        -- AXI4-Lite slave (connect address bits [4:0])
        S_AXI_AWVALID     : in  std_logic;
        S_AXI_AWREADY     : out std_logic;
        S_AXI_AWADDR      : in  std_logic_vector(4 downto 0);
        S_AXI_AWPROT      : in  std_logic_vector(2 downto 0);
        S_AXI_WVALID      : in  std_logic;
        S_AXI_WREADY      : out std_logic;
        S_AXI_WDATA       : in  std_logic_vector(31 downto 0);
        S_AXI_WSTRB       : in  std_logic_vector(3 downto 0);
        S_AXI_BVALID      : out std_logic;
        S_AXI_BREADY      : in  std_logic;
        S_AXI_BRESP       : out std_logic_vector(1 downto 0);
        S_AXI_ARVALID     : in  std_logic;
        S_AXI_ARREADY     : out std_logic;
        S_AXI_ARADDR      : in  std_logic_vector(4 downto 0);
        S_AXI_ARPROT      : in  std_logic_vector(2 downto 0);
        S_AXI_RVALID      : out std_logic;
        S_AXI_RREADY      : in  std_logic;
        S_AXI_RDATA       : out std_logic_vector(31 downto 0);
        S_AXI_RRESP       : out std_logic_vector(1 downto 0);

        -- Line interface (to transceiver)
        o_txd             : out std_logic;
        i_rxd             : in  std_logic;
        o_de              : out std_logic;
        o_re_n            : out std_logic;
        o_rts_n           : out std_logic;
        i_cts_n           : in  std_logic;

        -- Interrupts
        o_uart_rx_int     : out std_logic;
        o_uart_tx_int     : out std_logic;
        o_uart_rxfifo_int : out std_logic;
        o_uart_txfifo_int : out std_logic
    );
end entity axiluart_phy;

architecture rtl of axiluart_phy is

    -- UART core AXI side
    signal u_awvalid, u_awready, u_wvalid, u_wready, u_bvalid, u_bready : std_logic;
    signal u_arvalid, u_arready, u_rvalid, u_rready                     : std_logic;
    signal u_bresp, u_rresp : std_logic_vector(1 downto 0);
    signal u_rdata          : std_logic_vector(31 downto 0);

    -- Write channel
    signal w_busy    : std_logic;
    signal w_sel_phy : std_logic;
    signal p_bvalid  : std_logic;
    signal aw_done   : std_logic;
    signal w_done    : std_logic;
    signal w_route_uart, w_route_phy, p_wr : std_logic;
    signal bvalid    : std_logic;          -- S_AXI_BVALID, read back below

    -- Read channel
    signal r_busy    : std_logic;
    signal r_sel_phy : std_logic;
    signal p_rvalid  : std_logic;
    signal ar_done   : std_logic;
    signal p_rdata   : std_logic_vector(31 downto 0);
    signal r_route_uart, r_route_phy, p_rd : std_logic;
    signal rvalid    : std_logic;          -- S_AXI_RVALID, read back below

    signal phy_ctrl, phy_timing, phy_status         : std_logic_vector(31 downto 0);
    signal phy_ctrl_wr, phy_timing_wr, phy_status_wr : std_logic;

    -- UART core <-> line adapter
    signal uart_txd, uart_rxd, tx_go, tx_active : std_logic;
    signal cts_n : std_logic;

begin

    -- -------------------------------------------------------------------------
    -- AXI4-Lite split: address bit 4 selects UART core (0) or PHY registers (1)
    -- One transaction per direction is in flight at a time.
    -- -------------------------------------------------------------------------

    -- Write channel
    w_route_uart <= w_busy and not w_sel_phy;
    w_route_phy  <= w_busy and w_sel_phy;
    p_wr         <= w_route_phy and not p_bvalid and S_AXI_AWVALID and S_AXI_WVALID;

    u_awvalid <= w_route_uart and not aw_done and S_AXI_AWVALID;
    u_wvalid  <= w_route_uart and not w_done  and S_AXI_WVALID;

    write_channel : process (S_AXI_ACLK, S_AXI_ARESETN)
    begin
        if S_AXI_ARESETN = '0' then
            w_busy    <= '0';
            w_sel_phy <= '0';
            p_bvalid  <= '0';
            aw_done   <= '0';
            w_done    <= '0';
        elsif rising_edge(S_AXI_ACLK) then
            if w_busy = '0' and S_AXI_AWVALID = '1' then
                w_busy    <= '1';
                w_sel_phy <= S_AXI_AWADDR(4);
            end if;
            if u_awvalid = '1' and u_awready = '1' then
                aw_done <= '1';
            end if;
            if u_wvalid = '1' and u_wready = '1' then
                w_done <= '1';
            end if;
            if p_wr = '1' then
                p_bvalid <= '1';
            end if;
            if bvalid = '1' and S_AXI_BREADY = '1' then
                p_bvalid <= '0';
                w_busy   <= '0';
                aw_done  <= '0';
                w_done   <= '0';
            end if;
        end if;
    end process;

    S_AXI_AWREADY <= (u_awready and not aw_done) when w_route_uart = '1' else p_wr;
    S_AXI_WREADY  <= (u_wready  and not w_done)  when w_route_uart = '1' else p_wr;
    bvalid        <= u_bvalid when w_route_uart = '1' else (w_route_phy and p_bvalid);
    S_AXI_BVALID  <= bvalid;
    S_AXI_BRESP   <= u_bresp  when w_route_uart = '1' else "00";

    -- Read channel
    r_route_uart <= r_busy and not r_sel_phy;
    r_route_phy  <= r_busy and r_sel_phy;
    p_rd         <= r_route_phy and not p_rvalid and S_AXI_ARVALID;

    u_arvalid <= r_route_uart and not ar_done and S_AXI_ARVALID;

    read_channel : process (S_AXI_ACLK, S_AXI_ARESETN)
    begin
        if S_AXI_ARESETN = '0' then
            r_busy    <= '0';
            r_sel_phy <= '0';
            p_rvalid  <= '0';
            ar_done   <= '0';
        elsif rising_edge(S_AXI_ACLK) then
            if r_busy = '0' and S_AXI_ARVALID = '1' then
                r_busy    <= '1';
                r_sel_phy <= S_AXI_ARADDR(4);
            end if;
            if u_arvalid = '1' and u_arready = '1' then
                ar_done <= '1';
            end if;
            if p_rd = '1' then
                p_rvalid <= '1';
            end if;
            if rvalid = '1' and S_AXI_RREADY = '1' then
                p_rvalid <= '0';
                r_busy   <= '0';
                ar_done  <= '0';
            end if;
        end if;
    end process;

    -- PHY read data: datapath, read only while S_AXI_RVALID is high, so not
    -- reset (RST-11) and in its own clock-only process (RST-12).
    read_data : process (S_AXI_ACLK)
    begin
        if rising_edge(S_AXI_ACLK) then
            if p_rd = '1' then
                case S_AXI_ARADDR(3 downto 2) is
                    when "00"   => p_rdata <= phy_ctrl;
                    when "01"   => p_rdata <= phy_timing;
                    when "10"   => p_rdata <= phy_status;
                    when others => p_rdata <= (others => '0');
                end case;
            end if;
        end if;
    end process;

    S_AXI_ARREADY <= (u_arready and not ar_done) when r_route_uart = '1' else p_rd;
    rvalid        <= u_rvalid when r_route_uart = '1' else (r_route_phy and p_rvalid);
    S_AXI_RVALID  <= rvalid;
    S_AXI_RDATA   <= u_rdata  when r_route_uart = '1' else p_rdata;
    S_AXI_RRESP   <= u_rresp  when r_route_uart = '1' else "00";

    -- PHY register write strobes (full-word writes)
    phy_ctrl_wr   <= p_wr when S_AXI_AWADDR(3 downto 2) = "00" else '0';
    phy_timing_wr <= p_wr when S_AXI_AWADDR(3 downto 2) = "01" else '0';
    phy_status_wr <= p_wr when S_AXI_AWADDR(3 downto 2) = "10" else '0';

    -- -------------------------------------------------------------------------
    -- UART core
    -- -------------------------------------------------------------------------
    u_bready <= w_route_uart and S_AXI_BREADY;
    u_rready <= r_route_uart and S_AXI_RREADY;
    cts_n    <= i_cts_n when HAS_FLOW else '0';

    u_uart : entity work.axiluart_v2
        generic map (
            INITIAL_SETUP                 => INITIAL_SETUP,
            LGFLEN                        => LGFLEN,
            HARDWARE_FLOW_CONTROL_PRESENT => HAS_FLOW,
            C_AXI_ADDR_WIDTH              => 4
        )
        port map (
            S_AXI_ACLK        => S_AXI_ACLK,
            S_AXI_ARESETN     => S_AXI_ARESETN,
            S_AXI_AWVALID     => u_awvalid,
            S_AXI_AWREADY     => u_awready,
            S_AXI_AWADDR      => S_AXI_AWADDR(3 downto 0),
            S_AXI_AWPROT      => S_AXI_AWPROT,
            S_AXI_WVALID      => u_wvalid,
            S_AXI_WREADY      => u_wready,
            S_AXI_WDATA       => S_AXI_WDATA,
            S_AXI_WSTRB       => S_AXI_WSTRB,
            S_AXI_BVALID      => u_bvalid,
            S_AXI_BREADY      => u_bready,
            S_AXI_BRESP       => u_bresp,
            S_AXI_ARVALID     => u_arvalid,
            S_AXI_ARREADY     => u_arready,
            S_AXI_ARADDR      => S_AXI_ARADDR(3 downto 0),
            S_AXI_ARPROT      => S_AXI_ARPROT,
            S_AXI_RVALID      => u_rvalid,
            S_AXI_RREADY      => u_rready,
            S_AXI_RDATA       => u_rdata,
            S_AXI_RRESP       => u_rresp,
            i_uart_rx         => uart_rxd,
            o_uart_tx         => uart_txd,
            i_cts_n           => cts_n,
            o_rts_n           => o_rts_n,
            o_uart_rx_int     => o_uart_rx_int,
            o_uart_tx_int     => o_uart_tx_int,
            o_uart_rxfifo_int => o_uart_rxfifo_int,
            o_uart_txfifo_int => o_uart_txfifo_int,
            i_tx_go           => tx_go,
            o_tx_active       => tx_active
        );

    -- -------------------------------------------------------------------------
    -- Line interface adapter
    -- -------------------------------------------------------------------------
    u_phy : entity work.uart_phy_adapter
        generic map (
            HAS_TX     => HAS_TX,
            HAS_RX     => HAS_RX,
            HAS_DE     => HAS_DE,
            HAS_RE     => HAS_RE,
            HAS_FLOW   => HAS_FLOW,
            DEF_CTRL   => DEF_CTRL,
            DEF_TIMING => DEF_TIMING
        )
        port map (
            i_clk            => S_AXI_ACLK,
            rst_n            => S_AXI_ARESETN,
            i_ctrl_wr        => phy_ctrl_wr,
            i_timing_wr      => phy_timing_wr,
            i_status_wr      => phy_status_wr,
            i_wdata          => S_AXI_WDATA,
            o_ctrl           => phy_ctrl,
            o_timing         => phy_timing,
            o_status         => phy_status,
            i_uart_txd       => uart_txd,
            i_uart_tx_active => tx_active,
            o_uart_tx_go     => tx_go,
            o_uart_rxd       => uart_rxd,
            o_txd            => o_txd,
            i_rxd            => i_rxd,
            o_de             => o_de,
            o_re_n           => o_re_n
        );

end architecture rtl;
