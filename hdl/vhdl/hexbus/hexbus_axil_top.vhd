--------------------------------------------------------------------------------
-- Entity      : hexbus_axil_top
-- Standard    : VHDL-93
-- Translated  : from hdl/v2005/hexbus/hexbus_axil_top.v. The 1:1 translation
--               (proven equal to the Verilog, tests/test_hexbus_vhdl.py) is
--               ref/hexbus_axil_top.vhd.
-- Reset       : docs/RESET_STANDARD.md (roadmap step 3.5), checked equal to
--               ref/ after reset (hdl/vhdl/hexbus/hexbus_reset_v3.py).
--               S_AXI_ARESETN comes from the system reset bridge (RST-01,
--               RST-02, RST-21) and drives rst_n on all 11 leaf instances
--               directly with no combinational logic or inversion (RST-04).
--               dec_reset (from hbdechex on hexbus 'T') drives i_reset on the
--               8 protocol leaves (hbpack, hbauto, hbexecaxi, hbints, hbidle,
--               hbdeword, hbgenhex, hbnewline) as a strictly synchronous soft
--               reset (RST-14); rxuartlite, hbdechex, and txuartlite only take
--               hard reset rst_n. No registers or := initial values here
--               (RST-07).
--
-- Purpose     : UART to AXI4-Lite master debug bridge based on the ZipCPU
--               hexbus (hbaxil). Internal soft reset is driven by the hexbus
--               'T' reset command; hard reset comes from S_AXI_ARESETN.
--------------------------------------------------------------------------------
-- Copyright (C) 2017-2026, AXIL Studio / Gisselquist Technology, LLC
-- Derived from ZipCPU dbgbus (LGPL v3) and wbuart32 (GPL v3).
--------------------------------------------------------------------------------
library ieee;
use ieee.std_logic_1164.all;

entity hexbus_axil_top is
    generic (
        CLK_FREQ_HZ      : positive := 50000000;
        BAUD_RATE        : positive := 115200;
        C_AXI_ADDR_WIDTH : integer range 8 to 32 := 32
    );
    port (
        S_AXI_ACLK    : in  std_logic;
        S_AXI_ARESETN : in  std_logic;
        i_uart_rx     : in  std_logic;
        o_uart_tx     : out std_logic;
        i_interrupt   : in  std_logic;
        M_AXI_AWVALID : out std_logic;
        M_AXI_AWREADY : in  std_logic;
        M_AXI_AWADDR  : out std_logic_vector(C_AXI_ADDR_WIDTH - 1 downto 0);
        M_AXI_AWPROT  : out std_logic_vector(2 downto 0);
        M_AXI_WVALID  : out std_logic;
        M_AXI_WREADY  : in  std_logic;
        M_AXI_WDATA   : out std_logic_vector(31 downto 0);
        M_AXI_WSTRB   : out std_logic_vector(3 downto 0);
        M_AXI_BVALID  : in  std_logic;
        M_AXI_BREADY  : out std_logic;
        M_AXI_BRESP   : in  std_logic_vector(1 downto 0);
        M_AXI_ARVALID : out std_logic;
        M_AXI_ARREADY : in  std_logic;
        M_AXI_ARADDR  : out std_logic_vector(C_AXI_ADDR_WIDTH - 1 downto 0);
        M_AXI_ARPROT  : out std_logic_vector(2 downto 0);
        M_AXI_RVALID  : in  std_logic;
        M_AXI_RREADY  : out std_logic;
        M_AXI_RDATA   : in  std_logic_vector(31 downto 0);
        M_AXI_RRESP   : in  std_logic_vector(1 downto 0);
        M_AXI_AWLEN   : out std_logic_vector(7 downto 0);
        M_AXI_AWSIZE  : out std_logic_vector(2 downto 0);
        M_AXI_AWBURST : out std_logic_vector(1 downto 0);
        M_AXI_WLAST   : out std_logic;
        M_AXI_ARLEN   : out std_logic_vector(7 downto 0);
        M_AXI_ARSIZE  : out std_logic_vector(2 downto 0);
        M_AXI_ARBURST : out std_logic_vector(1 downto 0)
    );
end entity hexbus_axil_top;

architecture rtl of hexbus_axil_top is

    constant AW  : integer := C_AXI_ADDR_WIDTH - 2;
    constant CPB : integer := CLK_FREQ_HZ / BAUD_RATE;

    signal i_clk     : std_logic;

    signal rx_stb    : std_logic;
    signal rx_byte   : std_logic_vector(7 downto 0);
    signal dec_stb   : std_logic;
    signal dec_reset : std_logic;
    signal dec_bits  : std_logic_vector(4 downto 0);
    signal iw_stb    : std_logic;
    signal iw_word   : std_logic_vector(33 downto 0);
    signal auto_stb  : std_logic;
    signal auto_word : std_logic_vector(33 downto 0);
    signal exec_busy : std_logic;
    signal ow_stb    : std_logic;
    signal ow_word   : std_logic_vector(33 downto 0);
    signal int_busy  : std_logic;
    signal int_stb   : std_logic;
    signal idl_busy  : std_logic;
    signal idl_stb   : std_logic;
    signal int_word  : std_logic_vector(33 downto 0);
    signal idl_word  : std_logic_vector(33 downto 0);
    signal hb_busy   : std_logic;
    signal hb_stb    : std_logic;
    signal hx_busy   : std_logic;
    signal hx_stb    : std_logic;
    signal nl_busy   : std_logic;
    signal tx_stb    : std_logic;
    signal tx_busy   : std_logic;
    signal hb_bits   : std_logic_vector(4 downto 0);
    signal hx_byte   : std_logic_vector(6 downto 0);
    signal tx_byte   : std_logic_vector(6 downto 0);
    signal tx_data   : std_logic_vector(7 downto 0);

begin

    M_AXI_AWLEN   <= x"00";
    M_AXI_AWSIZE  <= "010";
    M_AXI_AWBURST <= "01";
    M_AXI_WLAST   <= '1';
    M_AXI_ARLEN   <= x"00";
    M_AXI_ARSIZE  <= "010";
    M_AXI_ARBURST <= "01";

    i_clk   <= S_AXI_ACLK;
    tx_data <= '0' & tx_byte;

    u_rx : entity work.rxuartlite
        generic map (
            TIMER_BITS      => 24,
            CLOCKS_PER_BAUD => CPB
        )
        port map (
            i_clk     => i_clk,
            rst_n     => S_AXI_ARESETN,
            i_uart_rx => i_uart_rx,
            o_wr      => rx_stb,
            o_data    => rx_byte
        );

    u_dechex : entity work.hbdechex
        port map (
            i_clk     => i_clk,
            rst_n     => S_AXI_ARESETN,
            i_stb     => rx_stb,
            i_byte    => rx_byte,
            o_dh_stb  => dec_stb,
            o_reset   => dec_reset,
            o_dh_bits => dec_bits
        );

    u_pack : entity work.hbpack
        port map (
            i_clk      => i_clk,
            rst_n      => S_AXI_ARESETN,
            i_reset    => dec_reset,
            i_stb      => dec_stb,
            i_bits     => dec_bits,
            o_pck_stb  => iw_stb,
            o_pck_word => iw_word
        );

    u_auto : entity work.hbauto
        generic map (
            MAX_SCAN => 16,
            SCAN_AW  => 4
        )
        port map (
            i_clk       => i_clk,
            rst_n       => S_AXI_ARESETN,
            i_reset     => dec_reset,
            i_cmd_stb   => iw_stb,
            i_cmd_word  => iw_word,
            o_cmd_stb   => auto_stb,
            o_cmd_word  => auto_word,
            i_exec_busy => exec_busy,
            i_rsp_stb   => ow_stb,
            i_rsp_word  => ow_word,
            i_int_busy  => int_busy,
            i_idl_busy  => idl_busy
        );

    u_exec : entity work.hbexecaxi
        generic map (
            ADDRESS_WIDTH => AW,
            OPT_LOWPOWER  => false
        )
        port map (
            i_clk         => i_clk,
            rst_n         => S_AXI_ARESETN,
            i_reset       => dec_reset,
            i_cmd_stb     => auto_stb,
            i_cmd_word    => auto_word,
            o_cmd_busy    => exec_busy,
            o_rsp_stb     => ow_stb,
            o_rsp_word    => ow_word,
            M_AXI_AWVALID => M_AXI_AWVALID,
            M_AXI_AWREADY => M_AXI_AWREADY,
            M_AXI_AWADDR  => M_AXI_AWADDR,
            M_AXI_AWPROT  => M_AXI_AWPROT,
            M_AXI_WVALID  => M_AXI_WVALID,
            M_AXI_WREADY  => M_AXI_WREADY,
            M_AXI_WDATA   => M_AXI_WDATA,
            M_AXI_WSTRB   => M_AXI_WSTRB,
            M_AXI_BVALID  => M_AXI_BVALID,
            M_AXI_BREADY  => M_AXI_BREADY,
            M_AXI_BRESP   => M_AXI_BRESP,
            M_AXI_ARVALID => M_AXI_ARVALID,
            M_AXI_ARREADY => M_AXI_ARREADY,
            M_AXI_ARADDR  => M_AXI_ARADDR,
            M_AXI_ARPROT  => M_AXI_ARPROT,
            M_AXI_RVALID  => M_AXI_RVALID,
            M_AXI_RREADY  => M_AXI_RREADY,
            M_AXI_RDATA   => M_AXI_RDATA,
            M_AXI_RRESP   => M_AXI_RRESP
        );

    u_ints : entity work.hbints
        port map (
            i_clk       => i_clk,
            rst_n       => S_AXI_ARESETN,
            i_reset     => dec_reset,
            i_interrupt => i_interrupt,
            i_stb       => ow_stb,
            i_word      => ow_word,
            o_int_busy  => int_busy,
            o_int_stb   => int_stb,
            o_int_word  => int_word,
            i_busy      => idl_busy
        );

    u_idle : entity work.hbidle
        port map (
            i_clk      => i_clk,
            rst_n      => S_AXI_ARESETN,
            i_reset    => dec_reset,
            i_cmd_stb  => int_stb,
            i_cmd_word => int_word,
            o_idl_busy => idl_busy,
            o_idl_stb  => idl_stb,
            o_idl_word => idl_word,
            i_busy     => hb_busy
        );

    u_deword : entity work.hbdeword
        port map (
            i_clk     => i_clk,
            rst_n     => S_AXI_ARESETN,
            i_reset   => dec_reset,
            i_stb     => idl_stb,
            i_word    => idl_word,
            o_dw_busy => hb_busy,
            o_dw_stb  => hb_stb,
            o_dw_bits => hb_bits,
            i_tx_busy => hx_busy
        );

    u_genhex : entity work.hbgenhex
        port map (
            i_clk     => i_clk,
            rst_n     => S_AXI_ARESETN,
            i_reset   => dec_reset,
            i_stb     => hb_stb,
            i_bits    => hb_bits,
            o_gx_busy => hx_busy,
            o_gx_stb  => hx_stb,
            o_gx_char => hx_byte,
            i_busy    => nl_busy
        );

    u_newline : entity work.hbnewline
        port map (
            i_clk     => i_clk,
            rst_n     => S_AXI_ARESETN,
            i_reset   => dec_reset,
            i_stb     => hx_stb,
            i_byte    => hx_byte,
            o_nl_busy => nl_busy,
            o_nl_stb  => tx_stb,
            o_nl_byte => tx_byte,
            i_busy    => tx_busy
        );

    u_tx : entity work.txuartlite
        generic map (
            TIMING_BITS     => 24,
            CLOCKS_PER_BAUD => CPB
        )
        port map (
            i_clk     => i_clk,
            rst_n     => S_AXI_ARESETN,
            i_wr      => tx_stb,
            i_data    => tx_data,
            o_uart_tx => o_uart_tx,
            o_busy    => tx_busy
        );

end architecture rtl;
