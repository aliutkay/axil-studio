# uart_hd_echo (temporary)

Half-duplex store-and-echo top around the UART IP (`axiluart_phy`). Not part of the app; kept here for
use in another project.

- `uart_hd_echo_top.vhd`: ports `i_clk`, `i_rst_n` (active low), `i_rxd`, `o_txd`, `o_de`, `o_re_n`.
  Receives into the RX FIFO, waits `ECHO_DELAY_MS` after the last byte, echoes the packet, then receives
  again. The delay counter (1 ms prescaler + millisecond counter) restarts on every new byte.
- `tb_uart_hd_echo.vhd`: GHDL testbench (two packets, measures the echo delay, PASS).

Generics:
- `CLK_FREQ_HZ` (default 50000000) and `BAUD_RATE` (default 115200, 8N1); clock / baud must be 16 .. 2**24-1.
- `ECHO_DELAY_MS` (1 .. 100000, default 1000 = 1 s). Keep it longer than one byte time (10 bits).
- `LGFLEN` (FIFO depth 2**LGFLEN = max packet, default 8).
- `DEF_TIMING` (DE TAIL / LEAD in clocks).

Compile order (VHDL-93):
`hdl/vhdl/common/reset_bridge.vhd`, `hdl/vhdl/common/skidbuffer.vhd`, `ips/uart/vhdl/ufifo.vhd`,
`rxuart.vhd`, `txuart_v2.vhd`, `axiluart_v2.vhd`, `uart_phy_adapter.vhd`, `axiluart_phy.vhd`,
`uart_hd_echo_top.vhd`.

Note: after reset the IP keeps its transmitter busy for a break time (16 bit times), so DE is high for
that time plus the DE tail.
