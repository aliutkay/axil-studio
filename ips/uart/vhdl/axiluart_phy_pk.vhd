--------------------------------------------------------------------------------
-- Entity      : axiluart_phy_pk
-- Standard    : VHDL-93
-- Description : Packed AXI4-Lite wrapper around axiluart_phy (pure wiring,
--               no registers, no reset logic). Forwards all generics unchanged
--               to entity work.axiluart_phy and packs/unpacks S_AXI_* onto
--               SLAVE_AXI_REQ / SLAVE_AXI_RSP using the same bit layout as
--               ips/uart/hdl/axiluart_phy_pk.v and axil_studio/core/axilpack.py.
--
-- Packed layout:
--   REQ [110:0] = AWADDR[110:79] AWPROT[78:76] AWVALID[75] WDATA[74:43]
--                 WSTRB[42:39] WVALID[38] BREADY[37] ARADDR[36:5] ARPROT[4:2]
--                 ARVALID[1] RREADY[0]
--   RSP [40:0]  = AWREADY[40] WREADY[39] BRESP[38:37] BVALID[36] ARREADY[35]
--                 RDATA[34:3] RRESP[2:1] RVALID[0]
--------------------------------------------------------------------------------
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

entity axiluart_phy_pk is
    generic (
        INITIAL_SETUP : std_logic_vector(30 downto 0) := std_logic_vector(to_unsigned(434, 31));
        LGFLEN        : integer range 2 to 10 := 4;
        HAS_TX        : boolean  := true;
        HAS_RX        : boolean  := true;
        HAS_DE        : boolean  := true;
        HAS_RE        : boolean  := true;
        HAS_FLOW      : boolean  := false;
        DEF_CTRL      : std_logic_vector(31 downto 0) := x"000000C2";
        DEF_TIMING    : std_logic_vector(31 downto 0) := x"00FA0032"
    );
    port (
        S_AXI_ACLK        : in  std_logic;
        S_AXI_ARESETN     : in  std_logic;
        o_txd             : out std_logic;
        i_rxd             : in  std_logic;
        o_de              : out std_logic;
        o_re_n            : out std_logic;
        o_rts_n           : out std_logic;
        i_cts_n           : in  std_logic;
        o_uart_rx_int     : out std_logic;
        o_uart_tx_int     : out std_logic;
        o_uart_rxfifo_int : out std_logic;
        o_uart_txfifo_int : out std_logic;
        SLAVE_AXI_REQ     : in  std_logic_vector(110 downto 0);
        SLAVE_AXI_RSP     : out std_logic_vector(40 downto 0)
    );
end entity axiluart_phy_pk;

architecture rtl of axiluart_phy_pk is

    signal s_awaddr  : std_logic_vector(4 downto 0);
    signal s_awprot  : std_logic_vector(2 downto 0);
    signal s_awvalid : std_logic;
    signal s_wdata   : std_logic_vector(31 downto 0);
    signal s_wstrb   : std_logic_vector(3 downto 0);
    signal s_wvalid  : std_logic;
    signal s_bready  : std_logic;
    signal s_araddr  : std_logic_vector(4 downto 0);
    signal s_arprot  : std_logic_vector(2 downto 0);
    signal s_arvalid : std_logic;
    signal s_rready  : std_logic;

    signal s_awready : std_logic;
    signal s_wready  : std_logic;
    signal s_bresp   : std_logic_vector(1 downto 0);
    signal s_bvalid  : std_logic;
    signal s_arready : std_logic;
    signal s_rdata   : std_logic_vector(31 downto 0);
    signal s_rresp   : std_logic_vector(1 downto 0);
    signal s_rvalid  : std_logic;

begin

    -- Unpack SLAVE_AXI_REQ (truncate 32-bit addresses to core [4:0])
    s_awaddr  <= SLAVE_AXI_REQ(83 downto 79);
    s_awprot  <= SLAVE_AXI_REQ(78 downto 76);
    s_awvalid <= SLAVE_AXI_REQ(75);
    s_wdata   <= SLAVE_AXI_REQ(74 downto 43);
    s_wstrb   <= SLAVE_AXI_REQ(42 downto 39);
    s_wvalid  <= SLAVE_AXI_REQ(38);
    s_bready  <= SLAVE_AXI_REQ(37);
    s_araddr  <= SLAVE_AXI_REQ(9 downto 5);
    s_arprot  <= SLAVE_AXI_REQ(4 downto 2);
    s_arvalid <= SLAVE_AXI_REQ(1);
    s_rready  <= SLAVE_AXI_REQ(0);

    -- Pack SLAVE_AXI_RSP
    SLAVE_AXI_RSP <= s_awready & s_wready & s_bresp & s_bvalid & s_arready & s_rdata & s_rresp & s_rvalid;

    u_core : entity work.axiluart_phy
        generic map (
            INITIAL_SETUP => INITIAL_SETUP,
            LGFLEN        => LGFLEN,
            HAS_TX        => HAS_TX,
            HAS_RX        => HAS_RX,
            HAS_DE        => HAS_DE,
            HAS_RE        => HAS_RE,
            HAS_FLOW      => HAS_FLOW,
            DEF_CTRL      => DEF_CTRL,
            DEF_TIMING    => DEF_TIMING
        )
        port map (
            S_AXI_ACLK        => S_AXI_ACLK,
            S_AXI_ARESETN     => S_AXI_ARESETN,
            S_AXI_AWVALID     => s_awvalid,
            S_AXI_AWREADY     => s_awready,
            S_AXI_AWADDR      => s_awaddr,
            S_AXI_AWPROT      => s_awprot,
            S_AXI_WVALID      => s_wvalid,
            S_AXI_WREADY      => s_wready,
            S_AXI_WDATA       => s_wdata,
            S_AXI_WSTRB       => s_wstrb,
            S_AXI_BVALID      => s_bvalid,
            S_AXI_BREADY      => s_bready,
            S_AXI_BRESP       => s_bresp,
            S_AXI_ARVALID     => s_arvalid,
            S_AXI_ARREADY     => s_arready,
            S_AXI_ARADDR      => s_araddr,
            S_AXI_ARPROT      => s_arprot,
            S_AXI_RVALID      => s_rvalid,
            S_AXI_RREADY      => s_rready,
            S_AXI_RDATA       => s_rdata,
            S_AXI_RRESP       => s_rresp,
            o_txd             => o_txd,
            i_rxd             => i_rxd,
            o_de              => o_de,
            o_re_n            => o_re_n,
            o_rts_n           => o_rts_n,
            i_cts_n           => i_cts_n,
            o_uart_rx_int     => o_uart_rx_int,
            o_uart_tx_int     => o_uart_tx_int,
            o_uart_rxfifo_int => o_uart_rxfifo_int,
            o_uart_txfifo_int => o_uart_txfifo_int
        );

end architecture rtl;
