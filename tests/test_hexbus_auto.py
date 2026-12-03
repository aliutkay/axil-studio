"""Tests for hbauto autonomous burst-read and periodic multi-address scan
(both Python HexbusLink/SimulatedHexbus and cycle-accurate Icarus Verilog RTL)."""

import glob
import os
import re
import shutil
import subprocess
import threading
import time

import pytest

from axil_studio.core import hexbus as H

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
V = os.path.join(ROOT, "hdl", "v2005")
IVERILOG = shutil.which("iverilog") and shutil.which("vvp")


# ===================================================================== Python tests
def test_simulated_read_burst_and_range_256_words():
    """256-word D-mem style read_burst and read_range over SimulatedHexbus."""
    link = H.HexbusLink(timeout=2.0)
    link.open(H.SIM_PORT, 115200)
    try:
        base = 0x03000400
        expected = [0xD0000000 + i for i in range(256)]
        for i, val in enumerate(expected):
            link.ser._mem[base + 4 * i] = val

        got = link.read_burst(base, 256, inc=True)
        assert got == expected

        got_range = link.read_range(base, base + 4 * 255)
        assert got_range == expected

        # Edge cases: count 0 and 1
        assert link.read_burst(base, 0) == []
        assert link.read_burst(base, 1) == [expected[0]]
        with pytest.raises(ValueError):
            link.read_range(base + 8, base)
    finally:
        link.close()


def test_simulated_fixed_address_burst_and_periodic_scan():
    """Fixed-address burst, 1-address and 3-address periodic streaming, and
    seamless auto-stop when a normal read/write is issued."""
    link = H.HexbusLink(timeout=2.0)
    link.open(H.SIM_PORT, 115200)
    try:
        # Fixed-address burst on a plain address
        link.write(0x40000010, 0x12345678)
        assert link.read_burst(0x40000010, 5, inc=False) == [0x12345678] * 5

        # 3-address periodic scan using callback
        addrs = [0x40000010, 0x40000020, 0x40000030]
        vals = {0x40000010: 0xAAAA0001, 0x40000020: 0xBBBB0002, 0x40000030: 0xCCCC0003}
        for a, v in vals.items():
            link.write(a, v)

        samples = []
        done = threading.Event()

        def on_sample(a, v):
            samples.append((a, v))
            if len(samples) >= 9:  # 3 full sweeps
                done.set()

        link.start_periodic(addrs, period_clks=50_000, sample_cb=on_sample)
        assert link.periodic_active
        assert done.wait(timeout=2.0), f"only got {len(samples)} samples"

        # Verify order and values across sweeps
        for idx, (a, v) in enumerate(samples[:9]):
            exp_a = addrs[idx % 3]
            assert a == exp_a and v == vals[exp_a]

        # Calling a normal read/write automatically stops periodic streaming
        # with zero stale periodic tokens leaking into the new transaction.
        link.write(0x40000040, 0xCAFEBABE)
        assert not link.periodic_active
        assert link.read(0x40000040) == 0xCAFEBABE

        # 1-address periodic scan via queue API (sample_cb=None)
        link.start_periodic([0x40000040], period_clks=50_000)
        assert link.periodic_active
        got_s = [link.get_periodic_sample(timeout=1.0) for _ in range(3)]
        assert got_s == [(0x40000040, 0xCAFEBABE)] * 3
        link.stop_periodic()
        assert not link.periodic_active

        # Validation checks
        with pytest.raises(ValueError):
            link.start_periodic([], 50_000)
        with pytest.raises(ValueError):
            link.start_periodic([0x100 + 4 * i for i in range(17)], 50_000)
        with pytest.raises(ValueError):
            link.start_periodic([0x100], 1)
    finally:
        link.close()


def test_run_batch_coalesces_incrementing_and_fixed_reads():
    """run_batch coalesces consecutive +4 reads into read_burst(inc=True) and
    consecutive same-address reads into read_burst(inc=False)."""
    class _SpyLink:
        def __init__(self):
            self.calls = []
            self.mem = {0x400 + 4 * i: 0x1000 + i for i in range(8)}
            self.mem[0x10] = 0x55
            self.mem[0x20] = 0x99

        def read(self, addr):
            self.calls.append(("read", addr))
            return self.mem[addr]

        def read_burst(self, addr, count, inc=True):
            self.calls.append(("read_burst", addr, count, inc))
            return [self.mem[addr + (4 * k if inc else 0)] for k in range(count)]

        def write(self, addr, value):
            self.calls.append(("write", addr, value))
            self.mem[addr] = value

        def write_many(self, addr, values):
            self.calls.append(("write_many", addr, list(values)))
            for v in values:
                self.mem[addr] = v

    link = _SpyLink()
    steps = [
        ("read", 0x10, 0),
        ("read", 0x400, 0),
        ("read", 0x404, 0),
        ("read", 0x408, 0),
        ("read", 0x40C, 0),
        ("write", 0x20, 0xAA),
        ("read", 0x20, 0),
        ("read", 0x20, 0),
        ("read", 0x20, 0),
    ]
    out, reads = H.run_batch(link, steps)
    assert out == [0x55, 0x1000, 0x1001, 0x1002, 0x1003, None, 0xAA, 0xAA, 0xAA]
    assert reads == [
        (0x10, 0x55),
        (0x400, 0x1000), (0x404, 0x1001), (0x408, 0x1002), (0x40C, 0x1003),
        (0x20, 0xAA), (0x20, 0xAA), (0x20, 0xAA),
    ]
    assert link.calls == [
        ("read", 0x10),
        ("read_burst", 0x400, 4, True),
        ("write", 0x20, 0xAA),
        ("read_burst", 0x20, 3, False),
    ]


# ===================================================================== RTL simulation
_TB_HBAUTO = r"""
`timescale 1ns/1ps
`default_nettype none

module tb_hbauto;
    parameter integer CPB = 8; // fast UART for simulation (CLK=800kHz, BAUD=100k)

    reg clk = 0;
    reg rst_n = 0;
    reg uart_rx = 1'b1;
    wire uart_tx;

    // AXI4-Lite wires
    wire        awvalid, wvalid, bready, arvalid, rready;
    reg         awready = 1'b0, wready = 1'b0, bvalid = 1'b0;
    reg         arready = 1'b0, rvalid = 1'b0;
    wire [31:0] awaddr, wdata, araddr;
    wire [2:0]  awprot, arprot;
    wire [3:0]  wstrb;
    reg  [1:0]  bresp = 2'b00, rresp = 2'b00;
    reg  [31:0] rdata = 32'd0;
    wire [7:0]  awlen, arlen;
    wire [2:0]  awsize, arsize;
    wire [1:0]  awburst, arburst;
    wire        wlast;

    hexbus_axil_top #(
        .CLK_FREQ_HZ      (800_000),
        .BAUD_RATE        (100_000),
        .C_AXI_ADDR_WIDTH (32)
    ) dut (
        .S_AXI_ACLK    (clk),
        .S_AXI_ARESETN (rst_n),
        .i_uart_rx     (uart_rx),
        .o_uart_tx     (uart_tx),
        .i_interrupt   (1'b0),
        .M_AXI_AWVALID (awvalid), .M_AXI_AWREADY (awready),
        .M_AXI_AWADDR  (awaddr),  .M_AXI_AWPROT  (awprot),
        .M_AXI_WVALID  (wvalid),  .M_AXI_WREADY  (wready),
        .M_AXI_WDATA   (wdata),   .M_AXI_WSTRB   (wstrb),
        .M_AXI_BVALID  (bvalid),  .M_AXI_BREADY  (bready),
        .M_AXI_BRESP   (bresp),
        .M_AXI_ARVALID (arvalid), .M_AXI_ARREADY (arready),
        .M_AXI_ARADDR  (araddr),  .M_AXI_ARPROT  (arprot),
        .M_AXI_RVALID  (rvalid),  .M_AXI_RREADY  (rready),
        .M_AXI_RDATA   (rdata),   .M_AXI_RRESP   (rresp),
        .M_AXI_AWLEN   (awlen),   .M_AXI_AWSIZE  (awsize),
        .M_AXI_AWBURST (awburst), .M_AXI_WLAST   (wlast),
        .M_AXI_ARLEN   (arlen),   .M_AXI_ARSIZE  (arsize),
        .M_AXI_ARBURST (arburst)
    );

    always #5 clk = !clk;

    // Simple AXI4-Lite slave:
    //   0x0000_0000 .. 0x0000_003C : 16 status/counter regs (live counters for 0x10/0x20/0x30,
    //                                FIFO read counter at 0x04, general regs elsewhere)
    //   0x0000_0400 .. 0x0000_07FC : 256-word D-mem (initialized to 0xD000_0000 + i)
    //   anything else              : DECERR (2'b11)
    reg [31:0] dmem [0:255];
    reg [31:0] regs [0:15];
    reg [31:0] fifo_cnt;
    reg [31:0] live_a, live_b, live_c;
    reg [31:0] clk_cycle;
    integer i;

    initial begin
        for (i = 0; i < 256; i = i + 1) dmem[i] = 32'hD000_0000 + i;
        for (i = 0; i < 16;  i = i + 1) regs[i] = 32'hA000_0000 + i;
        fifo_cnt = 32'h0000_0001;
        live_a   = 32'h1100_0001;
        live_b   = 32'h2200_0001;
        live_c   = 32'h3300_0001;
        clk_cycle = 0;
    end

    always @(posedge clk) begin
        clk_cycle <= clk_cycle + 1;
        if (!rst_n) begin
            awready <= 0; wready <= 0; bvalid <= 0; bresp <= 0;
            arready <= 0; rvalid <= 0; rresp <= 0; rdata <= 0;
        end else begin
            // Write channel
            awready <= 0; wready <= 0;
            if (bvalid && bready) bvalid <= 0;
            if (awvalid && wvalid && !bvalid && !awready) begin
                awready <= 1;
                wready  <= 1;
                bvalid  <= 1;
                if (awaddr >= 32'h0000_0400 && awaddr <= 32'h0000_07FC) begin
                    dmem[awaddr[9:2]] <= wdata;
                    bresp <= 2'b00;
                end else if (awaddr <= 32'h0000_003C) begin
                    regs[awaddr[5:2]] <= wdata;
                    bresp <= 2'b00;
                end else begin
                    bresp <= 2'b11;
                end
            end

            // Read channel (compliant registered RVALID after AR handshake)
            arready <= 0;
            if (rvalid && rready) rvalid <= 0;
            if (arvalid && !rvalid && !arready) begin
                arready <= 1;
                rvalid  <= 1;
                if (araddr >= 32'h0000_0400 && araddr <= 32'h0000_07FC) begin
                    rdata <= dmem[araddr[9:2]];
                    rresp <= 2'b00;
                end else if (araddr == 32'h0000_0004) begin
                    rdata    <= fifo_cnt;
                    fifo_cnt <= fifo_cnt + 1;
                    rresp    <= 2'b00;
                end else if (araddr == 32'h0000_0010) begin
                    rdata  <= live_a;
                    live_a <= live_a + 1;
                    rresp  <= 2'b00;
                end else if (araddr == 32'h0000_0020) begin
                    rdata  <= live_b;
                    live_b <= live_b + 1;
                    rresp  <= 2'b00;
                end else if (araddr == 32'h0000_0030) begin
                    rdata  <= live_c;
                    live_c <= live_c + 1;
                    rresp  <= 2'b00;
                end else if (araddr <= 32'h0000_003C) begin
                    rdata <= regs[araddr[5:2]];
                    rresp <= 2'b00;
                end else begin
                    rdata <= 32'h0;
                    rresp <= 2'b11; // DECERR
                end
            end
        end
    end

    // Record timestamps of AR handshakes for period verification
    integer ar_log_en = 0;
    always @(posedge clk) begin
        if (ar_log_en && arvalid && arready)
            $display("AR @%0d %08x", clk_cycle, araddr);
    end

    // UART TX helper (PC -> FPGA)
    task send_byte(input [7:0] c);
        integer bi;
        begin
            uart_rx = 1'b0; repeat (CPB) @(posedge clk);
            for (bi = 0; bi < 8; bi = bi + 1) begin
                uart_rx = c[bi];
                repeat (CPB) @(posedge clk);
            end
            uart_rx = 1'b1; repeat (2 * CPB) @(posedge clk);
        end
    endtask

    task send_str(input [8*64-1:0] s);
        integer k;
        begin
            for (k = 63; k >= 0; k = k - 1)
                if (s[8*k +: 8] != 8'd0)
                    send_byte(s[8*k +: 8]);
        end
    endtask

    // UART RX monitor (FPGA -> PC)
    integer rb;
    reg [7:0] rch;
    always begin
        @(negedge uart_tx);
        repeat (CPB + CPB / 2) @(posedge clk);
        for (rb = 0; rb < 8; rb = rb + 1) begin
            rch[rb] = uart_tx;
            repeat (CPB) @(posedge clk);
        end
        if (rch == 8'h0a)
            $write("\n");
        else if (rch != 8'h0d && rch != "Z")
            $write("%c", rch);
    end

    initial begin
        repeat (20) @(posedge clk);
        rst_n = 1'b1;
        repeat (500) @(posedge clk); // let power-on reset 'T\r\n' drain

        // 1. 256-word contiguous burst read (cmd_seq D-mem)
        $display("===TEST1_BURST256===");
        send_str("A00000400R100\n");
        // 2315 bytes * 10 bits * CPB = ~185,200 cycles; wait 220,000
        repeat (220000) @(posedge clk);
        $display("");

        // 2. Fixed-address burst read (8 beats from FIFO counter @ 0x04)
        $display("===TEST2_FIXED8===");
        send_str("A00000005R8\n");
        repeat (12000) @(posedge clk);
        $display("");

        // 3. 3-address periodic scan (every 8000 clocks) + exact timing check
        $display("===TEST3_PERIODIC3===");
        ar_log_en = 1;
        send_str("S0\nA00000010S1\nA00000020S1\nA00000030S1\nS1f40\n");
        // Wait for >3 sweeps (~28000 cycles)
        repeat (28000) @(posedge clk);
        ar_log_en = 0;

        // 4. Interrupt periodic scan directly with a new PC write+read (no S0!)
        $display("===TEST4_INTERRUPT===");
        send_str("A00000401Wcafebabe\n");
        repeat (4000) @(posedge clk);
        send_str("R\n");
        repeat (4000) @(posedge clk);
        $display("");

        // 5. Single-address periodic scan (no repeated A after beat 1)
        $display("===TEST5_PERIODIC1===");
        send_str("S0\nA00000010Sbb8\n"); // period = 3000 clocks
        repeat (11000) @(posedge clk);
        send_str("S0\n");
        repeat (4000) @(posedge clk);
        $display("");

        // 6. Backpressure stress test: period = 16 clocks (way faster than UART!)
        $display("===TEST6_BACKPRESSURE===");
        send_str("S0\nA00000010S1\nA00000020S1\nA00000030S1\nS10\n");
        repeat (15000) @(posedge clk);
        send_str("S0\n");
        repeat (6000) @(posedge clk);
        $display("");

        // 7. MAX_SCAN = 16 addresses (+ 17th ignored)
        $display("===TEST7_MAXSCAN16===");
        send_str("S0\n");
        send_str("A00000000S1\nA00000004S1\nA00000008S1\nA0000000cS1\n");
        send_str("A00000010S1\nA00000014S1\nA00000018S1\nA0000001cS1\n");
        send_str("A00000020S1\nA00000024S1\nA00000028S1\nA0000002cS1\n");
        send_str("A00000030S1\nA00000034S1\nA00000038S1\nA0000003cS1\n");
        send_str("A00000400S1\n"); // 17th must be ignored!
        send_str("S20000\n");      // large period so we get exactly 1 clean sweep
        repeat (35000) @(posedge clk);
        send_str("S0\n");
        repeat (5000) @(posedge clk);
        $display("");

        // 8. Bus error (DECERR) aborts burst cleanly
        $display("===TEST8_BUSERR===");
        // Start at 0x07F4 (3 valid words: 7F4, 7F8, 7FC; 4th @ 0x0800 -> DECERR!)
        send_str("A000007f4R10\n");
        repeat (10000) @(posedge clk);
        $display("");

        $display("===ALL_DONE===");
        $finish;
    end
endmodule

`default_nettype wire
"""


def _parse_tokens(text):
    """Parse hexbus ASCII output into [('A', val), ('R', val), ('K', val), ('E', None), ...]."""
    out = []
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c in "RKAS":
            val = int(text[i + 1:i + 9], 16)
            out.append((c, val))
            i += 9
        elif c in "TE":
            out.append((c, None))
            i += 1
        else:
            i += 1
    return out


@pytest.mark.skipif(not IVERILOG, reason="needs Icarus Verilog")
def test_hbauto_rtl_end_to_end(tmp_path):
    """Compile and simulate hexbus_axil_top + hbauto end-to-end over UART."""
    tb_path = tmp_path / "tb_hbauto.v"
    tb_path.write_text(_TB_HBAUTO)
    exe = str(tmp_path / "sim_hbauto")
    rtl = [os.path.join(V, "hexbus", f) for f in os.listdir(os.path.join(V, "hexbus"))
           if f.startswith(("hexbus_axil_top.", "hb"))] + [
        os.path.join(V, "wbuart32", "rxuartlite.v"),
        os.path.join(V, "wbuart32", "txuartlite.v"),
    ]
    comp = subprocess.run(["iverilog", "-g2005", "-o", exe, str(tb_path)] + rtl,
                          capture_output=True, text=True)
    assert comp.returncode == 0, comp.stderr
    run = subprocess.run(["vvp", "-n", exe], capture_output=True, text=True, check=True, timeout=120)
    out = run.stdout
    assert "===ALL_DONE===" in out, out

    def section(name):
        m = re.search(rf"==={name}===\n(.*?)(?====|\Z)", out, re.S)
        assert m, f"missing section {name}"
        return m.group(1)

    # 1. 256-word contiguous burst read
    t1 = section("TEST1_BURST256")
    toks1 = _parse_tokens(t1)
    assert toks1[0] == ("A", 0x00000400)
    r1 = [v for k, v in toks1[1:] if k == "R"]
    assert len(r1) == 256, f"expected 256 words, got {len(r1)}"
    assert r1 == [0xD0000000 + i for i in range(256)]
    # Verify single continuous burst line (no \n inserted mid-burst)
    non_empty_lines = [ln for ln in t1.splitlines() if ln.strip()]
    assert len(non_empty_lines) == 1, f"expected 1 continuous burst line, got {len(non_empty_lines)}"

    # 2. Fixed-address 8-beat burst read
    toks2 = _parse_tokens(section("TEST2_FIXED8"))
    assert toks2[0] == ("A", 0x00000005)
    assert toks2[1:] == [("R", i) for i in range(1, 9)]

    # 3. 3-address periodic scan (exact order, live incrementing data, exact 8000-clk period)
    t3 = section("TEST3_PERIODIC3")
    ar_lines = re.findall(r"AR @(\d+) ([0-9a-f]{8})", t3)
    sweep_starts = [int(cyc) for cyc, addr in ar_lines if addr == "00000010"]
    assert len(sweep_starts) >= 3, f"expected >=3 sweeps, got {sweep_starts}"
    for s0, s1 in zip(sweep_starts, sweep_starts[1:]):
        diff = s1 - s0
        assert 7995 <= diff <= 8005, f"expected ~8000 clk period, got {diff}"

    t3_uart = re.sub(r"AR @\d+ [0-9a-f]{8}\n", "", t3)
    toks3 = _parse_tokens(t3_uart)
    pairs3 = [(toks3[i][1] & ~3, toks3[i + 1][1]) for i in range(0, len(toks3) - 1, 2)
              if toks3[i][0] == "A" and toks3[i + 1][0] == "R"]
    assert len(pairs3) >= 9
    for idx in range(9):
        exp_addr = [0x10, 0x20, 0x30][idx % 3]
        exp_base = [0x11000001, 0x22000001, 0x33000001][idx % 3]
        sweep_num = idx // 3
        assert pairs3[idx] == (exp_addr, exp_base + sweep_num)

    # 4. Interrupt periodic scan directly with W + R (no S0 needed)
    toks4 = _parse_tokens(section("TEST4_INTERRUPT"))
    assert ("A", 0x00000401) in toks4
    assert ("K", 0x00000000) in toks4
    assert ("R", 0xCAFEBABE) in toks4

    # 5. Single-address periodic scan: A emitted ONCE, followed by R-only beats
    toks5 = _parse_tokens(section("TEST5_PERIODIC1"))
    a_toks5 = [t for t in toks5 if t[0] == "A"]
    r_toks5 = [t for t in toks5 if t[0] == "R"]
    assert len(a_toks5) == 1 and a_toks5[0][1] == 0x00000011
    assert len(r_toks5) >= 3
    # Values strictly increment by +1 with no gaps
    r_vals5 = [v for _, v in r_toks5]
    assert r_vals5 == [r_vals5[0] + k for k in range(len(r_vals5))]

    # 6. Backpressure stress test (period=16 clocks << UART frame time): zero dropped/corrupted pairs
    toks6 = _parse_tokens(section("TEST6_BACKPRESSURE"))
    assert len(toks6) >= 12
    # Every pair must alternate A -> R cleanly with consecutive live values
    for i in range(0, len(toks6) - 1, 2):
        assert toks6[i][0] == "A" and toks6[i + 1][0] == "R", f"broken framing at {i}: {toks6[i:i+2]}"
    vals_by_addr = {0x10: [], 0x20: [], 0x30: []}
    for i in range(0, len(toks6) - 1, 2):
        a = toks6[i][1] & ~3
        vals_by_addr[a].append(toks6[i + 1][1])
    for a, vs in vals_by_addr.items():
        assert len(vs) >= 2
        assert vs == [vs[0] + k for k in range(len(vs))], f"dropped sample on 0x{a:x}: {vs}"

    # 7. MAX_SCAN = 16 addresses (17th address 0x400 ignored)
    toks7 = _parse_tokens(section("TEST7_MAXSCAN16"))
    addrs7 = [v & ~3 for k, v in toks7 if k == "A"]
    assert addrs7 == [4 * k for k in range(16)], f"got {addrs7}"
    assert 0x400 not in addrs7

    # 8. Bus error (DECERR) aborts burst cleanly after 3 valid words
    toks8 = _parse_tokens(section("TEST8_BUSERR"))
    assert toks8 == [
        ("A", 0x000007F4),
        ("R", 0xD00000FD),
        ("R", 0xD00000FE),
        ("R", 0xD00000FF),
        ("E", None),
    ]


def test_bridge_without_hbauto_is_detected_and_read_word_by_word():
    """An FPGA built before hbauto: R<count> gives one word, S is ignored. The link
    finds out on the first burst and keeps working (word by word, no periodic scan)."""
    sim = H.SimulatedHexbus(hbauto=False)
    for i in range(8):
        sim._mem[0x400 + 4 * i] = 0x1000 + i
    link = H.HexbusLink(timeout=0.5)
    link.probe_s = 0.1
    link.attach(sim)
    try:
        assert link.hbauto is None
        assert link.read_burst(0x400, 8) == [0x1000 + i for i in range(8)]
        assert link.hbauto is False
        assert link.read_burst(0x404, 3, inc=False) == [0x1001] * 3
        out, _ = H.run_batch(link, [("read", 0x400 + 4 * i, 0) for i in range(4)] + [("write", 0x500, 7), ("read", 0x500, 0)])
        assert out == [0x1000, 0x1001, 0x1002, 0x1003, None, 7]
        with pytest.raises(H.HexbusError):
            link.start_periodic([0x400], 1000)
        assert not link.periodic_active
        assert link.read(0x408) == 0x1002
    finally:
        link.close()


def test_hbauto_bridge_is_detected_on_first_burst():
    link = H.HexbusLink(timeout=0.5)
    link.attach(H.SimulatedHexbus())
    try:
        link.start_periodic([0x10], 1_000_000)           # probes first, then scans
        assert link.hbauto is True and link.periodic_active
        link.stop_periodic()
        assert link.read_burst(0x400, 5) == [link.read(0x400 + 4 * i) for i in range(5)]
    finally:
        link.close()
