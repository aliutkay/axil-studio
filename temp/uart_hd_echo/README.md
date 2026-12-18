# uart_hd_echo (temporary)

Half-duplex store-and-echo top around the UART IP (`axiluart_phy`). Not part of the app; kept here for
use in another project.

- `uart_hd_echo_top.vhd`: ports `i_clk`, `i_rst_n` (active low), `i_rxd`, `o_txd`, `o_de`, `o_re_n`.
  Receives into the RX FIFO, waits `IDLE_BITS` bit times of silence, echoes the packet, then receives again.
- `tb_uart_hd_echo.vhd`: GHDL testbench (two packets, PASS).

Generics: `CLKS_PER_BAUD` (clock / baud, default 434), `LGFLEN` (FIFO depth 2**LGFLEN = max packet,
default 8), `IDLE_BITS` (default 30), `DEF_TIMING` (DE TAIL / LEAD in clocks).

Compile order (VHDL-93):
`hdl/vhdl/common/reset_bridge.vhd`, `hdl/vhdl/common/skidbuffer.vhd`, `ips/uart/vhdl/ufifo.vhd`,
`rxuart.vhd`, `txuart_v2.vhd`, `axiluart_v2.vhd`, `uart_phy_adapter.vhd`, `axiluart_phy.vhd`,
`uart_hd_echo_top.vhd`.

Note: after reset the IP keeps its transmitter busy for a break time (16 bit times), so DE is high for
that time plus the DE tail.
