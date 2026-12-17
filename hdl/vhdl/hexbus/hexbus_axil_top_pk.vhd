--------------------------------------------------------------------------------
-- Entity      : hexbus_axil_top_pk
-- Standard    : VHDL-93
-- Translated  : from hdl/v2005/hexbus/hexbus_axil_top_pk.v with generic
--               pass-through (defaults match the fixed Verilog wrapper).
--               The 1:1 translation (proven equal to the Verilog,
--               tests/test_hexbus_vhdl.py) is ref/hexbus_axil_top_pk.vhd.
-- Reset       : docs/RESET_STANDARD.md (roadmap step 3.5), checked equal to
--               ref/ after reset (hdl/vhdl/hexbus/hexbus_reset_v3.py).
--               Pure combinational packing wrapper (no registers, no := initial
--               values, RST-07). Passes S_AXI_ARESETN directly to
--               hexbus_axil_top (RST-04, RST-21).
--
-- Purpose     : Packed AXI4-Lite master wrapper around hexbus_axil_top.
--
-- Packed layout:
--   REQ [110:0] = AWADDR[110:79] AWPROT[78:76] AWVALID[75] WDATA[74:43]
--                 WSTRB[42:39] WVALID[38] BREADY[37] ARADDR[36:5] ARPROT[4:2]
--                 ARVALID[1] RREADY[0]
--   RSP [40:0]  = AWREADY[40] WREADY[39] BRESP[38:37] BVALID[36] ARREADY[35]
--                 RDATA[34:3] RRESP[2:1] RVALID[0]
--------------------------------------------------------------------------------
-- Copyright (C) 2017-2026, AXIL Studio / Gisselquist Technology, LLC
-- Derived from ZipCPU dbgbus (LGPL v3) and wbuart32 (GPL v3).
--------------------------------------------------------------------------------
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

entity hexbus_axil_top_pk is
    generic (
        CLK_FREQ_HZ      : positive := 50000000;
        BAUD_RATE        : positive := 115200;
        C_AXI_ADDR_WIDTH : integer range 8 to 32 := 32
    );
    port (
        S_AXI_ACLK     : in  std_logic;
        S_AXI_ARESETN  : in  std_logic;
        i_uart_rx      : in  std_logic;
        o_uart_tx      : out std_logic;
        i_interrupt    : in  std_logic;
        M_AXI_AWLEN    : out std_logic_vector(7 downto 0);
        M_AXI_AWSIZE   : out std_logic_vector(2 downto 0);
        M_AXI_AWBURST  : out std_logic_vector(1 downto 0);
        M_AXI_WLAST    : out std_logic;
        M_AXI_ARLEN    : out std_logic_vector(7 downto 0);
        M_AXI_ARSIZE   : out std_logic_vector(2 downto 0);
        M_AXI_ARBURST  : out std_logic_vector(1 downto 0);
        MASTER_AXI_REQ : out std_logic_vector(110 downto 0);
        MASTER_AXI_RSP : in  std_logic_vector(40 downto 0)
    );
end entity hexbus_axil_top_pk;

architecture rtl of hexbus_axil_top_pk is

    signal m_awvalid   : std_logic;
    signal m_awready   : std_logic;
    signal m_awaddr    : std_logic_vector(C_AXI_ADDR_WIDTH - 1 downto 0);
    signal m_awaddr_32 : std_logic_vector(31 downto 0);
    signal m_awprot    : std_logic_vector(2 downto 0);
    signal m_wvalid    : std_logic;
    signal m_wready    : std_logic;
    signal m_wdata     : std_logic_vector(31 downto 0);
    signal m_wstrb     : std_logic_vector(3 downto 0);
    signal m_bvalid    : std_logic;
    signal m_bready    : std_logic;
    signal m_bresp     : std_logic_vector(1 downto 0);
    signal m_arvalid   : std_logic;
    signal m_arready   : std_logic;
    signal m_araddr    : std_logic_vector(C_AXI_ADDR_WIDTH - 1 downto 0);
    signal m_araddr_32 : std_logic_vector(31 downto 0);
    signal m_arprot    : std_logic_vector(2 downto 0);
    signal m_rvalid    : std_logic;
    signal m_rready    : std_logic;
    signal m_rdata     : std_logic_vector(31 downto 0);
    signal m_rresp     : std_logic_vector(1 downto 0);

begin

    m_awaddr_32 <= std_logic_vector(resize(unsigned(m_awaddr), 32));
    m_araddr_32 <= std_logic_vector(resize(unsigned(m_araddr), 32));

    MASTER_AXI_REQ <= m_awaddr_32
                      & m_awprot
                      & m_awvalid
                      & m_wdata
                      & m_wstrb
                      & m_wvalid
                      & m_bready
                      & m_araddr_32
                      & m_arprot
                      & m_arvalid
                      & m_rready;

    m_awready <= MASTER_AXI_RSP(40);
    m_wready  <= MASTER_AXI_RSP(39);
    m_bresp   <= MASTER_AXI_RSP(38 downto 37);
    m_bvalid  <= MASTER_AXI_RSP(36);
    m_arready <= MASTER_AXI_RSP(35);
    m_rdata   <= MASTER_AXI_RSP(34 downto 3);
    m_rresp   <= MASTER_AXI_RSP(2 downto 1);
    m_rvalid  <= MASTER_AXI_RSP(0);

    u_core : entity work.hexbus_axil_top
        generic map (
            CLK_FREQ_HZ      => CLK_FREQ_HZ,
            BAUD_RATE        => BAUD_RATE,
            C_AXI_ADDR_WIDTH => C_AXI_ADDR_WIDTH
        )
        port map (
            S_AXI_ACLK    => S_AXI_ACLK,
            S_AXI_ARESETN => S_AXI_ARESETN,
            i_uart_rx     => i_uart_rx,
            o_uart_tx     => o_uart_tx,
            i_interrupt   => i_interrupt,
            M_AXI_AWVALID => m_awvalid,
            M_AXI_AWREADY => m_awready,
            M_AXI_AWADDR  => m_awaddr,
            M_AXI_AWPROT  => m_awprot,
            M_AXI_WVALID  => m_wvalid,
            M_AXI_WREADY  => m_wready,
            M_AXI_WDATA   => m_wdata,
            M_AXI_WSTRB   => m_wstrb,
            M_AXI_BVALID  => m_bvalid,
            M_AXI_BREADY  => m_bready,
            M_AXI_BRESP   => m_bresp,
            M_AXI_ARVALID => m_arvalid,
            M_AXI_ARREADY => m_arready,
            M_AXI_ARADDR  => m_araddr,
            M_AXI_ARPROT  => m_arprot,
            M_AXI_RVALID  => m_rvalid,
            M_AXI_RREADY  => m_rready,
            M_AXI_RDATA   => m_rdata,
            M_AXI_RRESP   => m_rresp,
            M_AXI_AWLEN   => M_AXI_AWLEN,
            M_AXI_AWSIZE  => M_AXI_AWSIZE,
            M_AXI_AWBURST => M_AXI_AWBURST,
            M_AXI_WLAST   => M_AXI_WLAST,
            M_AXI_ARLEN   => M_AXI_ARLEN,
            M_AXI_ARSIZE  => M_AXI_ARSIZE,
            M_AXI_ARBURST => M_AXI_ARBURST
        );

end architecture rtl;
