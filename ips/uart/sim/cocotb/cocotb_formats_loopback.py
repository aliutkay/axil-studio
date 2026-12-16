"""cocotb testbench for axiluart_phy (VHDL-93) reproducing tb_formats_loopback.

Sends gapless 100-byte TX->RX loopback bursts across six character formats
(5E1, 6O2, 7N1, 8N2, 8E1, 7O1) with TX_EN gated via PHY_CTRL, and checks
all received bytes, per-byte error flags, and sticky status flags using the
Python UART register/format model in ips/uart/interface/uart_phy.py.
"""

import sys
from pathlib import Path

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import RisingEdge, Timer, ValueChange

_IFC_DIR = str(Path(__file__).resolve().parents[2] / "interface")
if _IFC_DIR not in sys.path:
    sys.path.insert(0, _IFC_DIR)

import uart_phy as U  # noqa: E402

CLK_PERIOD_NS = 10
BAUD_DIV = 16
BURST_LEN = 100
FORMATS = [U.Fmt(name) for name in ("5E1", "6O2", "7N1", "8N2", "8E1", "7O1")]

CTRL_HOLD = U.CTRL_APPLY_NOW | U.CTRL_RX_EN | U.CTRL_DE_TX  # 0x80000082
CTRL_RUN = CTRL_HOLD | U.CTRL_TX_EN                         # 0x800000C2
STICKY_ERR_MASK = U.RX_PERR | U.RX_FERR | U.RX_BREAK | U.RX_OVFL
BYTE_ERR_MASK = U.RX_BYTE_PERR | U.RX_BYTE_FERR


async def _loopback(dut):
    """Continuously loop o_txd back into i_rxd."""
    while True:
        val = str(dut.o_txd.value)
        dut.i_rxd.value = 0 if val == "0" else 1
        await ValueChange(dut.o_txd)


async def wait_clks(clk, count):
    """Advance simulation by `count` clock periods and align to RisingEdge."""
    if count >= 20:
        await Timer(count * CLK_PERIOD_NS, unit="ns")
        await RisingEdge(clk)
    else:
        for _ in range(count):
            await RisingEdge(clk)


async def axi_write(dut, addr, data):
    """Perform one AXI4-Lite write transaction."""
    clk = dut.s_axi_aclk
    await RisingEdge(clk)
    dut.s_axi_awaddr.value = addr
    dut.s_axi_wdata.value = data & 0xFFFFFFFF
    dut.s_axi_awvalid.value = 1
    dut.s_axi_wvalid.value = 1
    dut.s_axi_bready.value = 1

    aw_done = False
    w_done = False
    while not (aw_done and w_done):
        await RisingEdge(clk)
        if not aw_done and int(dut.s_axi_awready.value) == 1:
            dut.s_axi_awvalid.value = 0
            aw_done = True
        if not w_done and int(dut.s_axi_wready.value) == 1:
            dut.s_axi_wvalid.value = 0
            w_done = True

    while True:
        await RisingEdge(clk)
        if int(dut.s_axi_bvalid.value) == 1:
            bresp = int(dut.s_axi_bresp.value)
            assert bresp == 0, f"AXI write BRESP={bresp} at addr 0x{addr:02X}"
            dut.s_axi_bready.value = 0
            break
    await RisingEdge(clk)


async def axi_read(dut, addr):
    """Perform one AXI4-Lite read transaction and return the 32-bit word."""
    clk = dut.s_axi_aclk
    await RisingEdge(clk)
    dut.s_axi_araddr.value = addr
    dut.s_axi_arvalid.value = 1
    dut.s_axi_rready.value = 1

    while True:
        await RisingEdge(clk)
        if int(dut.s_axi_arready.value) == 1:
            dut.s_axi_arvalid.value = 0
            break

    while True:
        await RisingEdge(clk)
        if int(dut.s_axi_rvalid.value) == 1:
            raw = dut.s_axi_rdata.value
            bits = str(raw)
            assert len(bits) == 32 and all(c in "01" for c in bits[:-8]), (
                f"unresolved upper bits in RDATA={bits} at addr 0x{addr:02X}"
            )
            if addr == U.RXREG and bits[-9] == "1":
                # Empty RX FIFO exposes uninitialized RAM bits on RXREG[7:0].
                low = "".join(c if c in "01" else "0" for c in bits[-8:])
                rdata = int(bits[:-8] + low, 2)
            else:
                rdata = int(raw)
            rresp = int(dut.s_axi_rresp.value)
            assert rresp == 0, f"AXI read RRESP={rresp} at addr 0x{addr:02X}"
            dut.s_axi_rready.value = 0
            break
    await RisingEdge(clk)
    return rdata


@cocotb.test()
async def formats_loopback(dut):
    """Loop back gapless 100-byte bursts across 5E1, 6O2, 7N1, 8N2, 8E1, 7O1."""
    dut.s_axi_aresetn.value = 0
    dut.s_axi_awvalid.value = 0
    dut.s_axi_wvalid.value = 0
    dut.s_axi_bready.value = 0
    dut.s_axi_arvalid.value = 0
    dut.s_axi_rready.value = 0
    dut.s_axi_awaddr.value = 0
    dut.s_axi_araddr.value = 0
    dut.s_axi_awprot.value = 0
    dut.s_axi_arprot.value = 0
    dut.s_axi_wdata.value = 0
    dut.s_axi_wstrb.value = 0xF
    dut.i_rxd.value = 1
    dut.i_cts_n.value = 0

    clk = dut.s_axi_aclk
    cocotb.start_soon(Clock(clk, CLK_PERIOD_NS, unit="ns").start())
    cocotb.start_soon(_loopback(dut))

    await wait_clks(clk, 5)
    dut.s_axi_aresetn.value = 1
    await wait_clks(clk, 50)

    for fmt in FORMATS:
        setup = fmt.setup_bits() | BAUD_DIV
        await axi_write(dut, U.SETUP, setup)
        await wait_clks(clk, 400)

        await axi_write(dut, U.PHY_CTRL, CTRL_HOLD)
        expected = [(i * 53 + 7) & fmt.mask for i in range(BURST_LEN)]
        for b in expected:
            await axi_write(dut, U.TXREG, b)
        await axi_write(dut, U.PHY_CTRL, CTRL_RUN)

        await wait_clks(clk, BURST_LEN * 13 * BAUD_DIV + 500)

        got = 0
        errs = 0
        last_v = 0
        for _ in range(BURST_LEN + 1):
            v = await axi_read(dut, U.RXREG)
            last_v = v
            if (v & U.RX_EMPTY) == 0:
                rx_byte = v & 0xFF
                if got >= BURST_LEN or rx_byte != expected[got] or (v & BYTE_ERR_MASK) != 0:
                    errs += 1
                got += 1

        sticky = (last_v & STICKY_ERR_MASK) >> 9
        dut._log.info(
            "format %s (setup 0x%08X): received %d/%d, errors %d, sticky 0x%X",
            fmt.text, setup, got, BURST_LEN, errs, sticky,
        )
        assert got == BURST_LEN, f"{fmt.text}: expected {BURST_LEN} bytes, got {got}"
        assert errs == 0, f"{fmt.text}: {errs} byte/flag mismatches"
        assert (last_v & U.RX_EMPTY) != 0, f"{fmt.text}: RX FIFO not empty after draining"
        assert (last_v & STICKY_ERR_MASK) == 0, (
            f"{fmt.text}: sticky error flags set (RXREG=0x{last_v:08X})"
        )
