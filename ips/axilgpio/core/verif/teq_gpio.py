"""Transaction-level equivalence of the GPIO pilot (roadmap 3.3b, D9, principle 8): ZipCPU's
axilgpio.v against the core + generated wrapper (gpio_regspec.py), with any handshake timing.

A formal miter (SymbiYosys, bounded model check):
- one sequencer issues the same AXI4-Lite transactions (read or write, any address, data and byte
  strobes) to both IPs, the next one only when both have answered;
- each IP has its own master whose valid / ready timing is free (any delays, BREADY / RREADY
  stalls), so the two IPs see the same transactions with different handshake timing; each IP may
  also have its own OPT_SKIDBUFFER / OPT_LOWPOWER;
- the input pins change only while no transaction is in flight, and a transaction starts only
  SETTLE clocks after the last change (the synchronizer and the edge flags have settled: an input
  edge and a clearing write in the same clock are timing-dependent by nature);
- asserted: every read returns the same data in both, with the same response; while both are idle
  (from the second idle clock on) the output pins and the interrupt pin are equal.

Run in WSL (oss-cad-suite):  tabbypy3 ips/axilgpio/core/verif/teq_gpio.py [--depth N]
"""

import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
CORE = os.path.dirname(HERE)
ROOT = os.path.abspath(os.path.join(CORE, "..", "..", ".."))
sys.path.insert(0, CORE)
import gpio_regspec as GR          # noqa: E402

ORIG = os.path.join(ROOT, "ips", "axilgpio", "hdl", "axilgpio.v")
SKID = os.path.join(ROOT, "hdl", "v2005", "common", "skidbuffer.v")
SETTLE = 4      # clocks from an input change to the next transaction (synchronizer 2 + edge flag 1, + 1)
DEPTH = 24      # BMC: 24 clocks ~5 min a set, 28 ~1 h (deeper runs deferred, phased verification)

# (NOUT, NIN, DEFAULT_OUTPUT, skid / lowpower of axilgpio.v, skid / lowpower of the new IP)
PARAM_SETS = [
    (30, 5, 0x00001234, (1, 0), (0, 0)),
    (30, 5, 0x00000000, (0, 1), (1, 1)),
    (32, 0, 0xA5A5A5A5, (1, 0), (1, 0)),
    (8, 32, 0x000000A5, (0, 0), (1, 0)),
    (1, 1, 0x00000001, (1, 1), (0, 1)),
]

DRIVER = r"""
// One AXI4-Lite master: the transaction from the sequencer, its own valid / ready timing
module teq_drv(
	input	wire		clk, rstn, start, wr,
	input	wire	[4:0]	addr,
	input	wire	[31:0]	data,
	input	wire	[3:0]	strb,
	input	wire		awgo, wgo, argo, bgo, rgo,	// free timing
	output	wire		AWVALID, WVALID, BREADY, ARVALID, RREADY,
	input	wire		AWREADY, WREADY, BVALID, ARREADY, RVALID,
	input	wire	[31:0]	RDATA,
	input	wire	[1:0]	BRESP, RRESP,
	output	wire		busy,
	output	reg	[31:0]	rdata,
	output	reg	[1:0]	resp
);
	reg	aw_need, w_need, b_need, ar_need, r_need, awv, wv, arv;
	initial	{ aw_need, w_need, b_need, ar_need, r_need, awv, wv, arv } = 0;
	initial	{ rdata, resp } = 0;
	always @(posedge clk)
	if (!rstn)
		{ aw_need, w_need, b_need, ar_need, r_need } <= 0;
	else begin
		if (start) begin
			aw_need <= wr; w_need <= wr; b_need <= wr;
			ar_need <= !wr; r_need <= !wr;
		end
		if (AWVALID && AWREADY) aw_need <= 0;
		if (WVALID && WREADY) w_need <= 0;
		if (ARVALID && ARREADY) ar_need <= 0;
		if (BVALID && BREADY) begin b_need <= 0; resp <= BRESP; end
		if (RVALID && RREADY) begin r_need <= 0; rdata <= RDATA; resp <= RRESP; end
	end
	always @(posedge clk)
	if (!rstn) { awv, wv, arv } <= 0;
	else begin
		if (AWVALID && AWREADY) awv <= 0; else if (aw_need && awgo) awv <= 1;
		if (WVALID && WREADY) wv <= 0; else if (w_need && wgo) wv <= 1;
		if (ARVALID && ARREADY) arv <= 0; else if (ar_need && argo) arv <= 1;
	end
	assign	AWVALID = awv;
	assign	WVALID = wv;
	assign	ARVALID = arv;
	assign	BREADY = b_need && bgo;
	assign	RREADY = r_need && rgo;
	assign	busy = aw_need || w_need || b_need || ar_need || r_need;
endmodule
"""


def miter(nout, nin, default_output, a_opts, b_opts, new_top):
    """Verilog of the miter top."""
    gw = max(nin, 1)
    ports = lambda p, gpio: f"""
		.S_AXI_ACLK(clk), .S_AXI_ARESETN(rstn),
		.S_AXI_AWVALID({p}_awvalid), .S_AXI_AWREADY({p}_awready), .S_AXI_AWADDR(t_addr), .S_AXI_AWPROT(3'd0),
		.S_AXI_WVALID({p}_wvalid), .S_AXI_WREADY({p}_wready), .S_AXI_WDATA(t_data), .S_AXI_WSTRB(t_strb),
		.S_AXI_BVALID({p}_bvalid), .S_AXI_BREADY({p}_bready), .S_AXI_BRESP({p}_bresp),
		.S_AXI_ARVALID({p}_arvalid), .S_AXI_ARREADY({p}_arready), .S_AXI_ARADDR(t_addr), .S_AXI_ARPROT(3'd0),
		.S_AXI_RVALID({p}_rvalid), .S_AXI_RREADY({p}_rready), .S_AXI_RDATA({p}_rdata), .S_AXI_RRESP({p}_rresp),
		.o_gpio({p}_gpio), .i_gpio({gpio}), .o_int({p}_int)"""
    drv = lambda p: f"""
	teq_drv {p}_drv(.clk(clk), .rstn(rstn), .start(start), .wr(t_wr), .addr(t_addr), .data(t_data), .strb(t_strb),
		.awgo({p}_awgo), .wgo({p}_wgo), .argo({p}_argo), .bgo({p}_bgo), .rgo({p}_rgo),
		.AWVALID({p}_awvalid), .WVALID({p}_wvalid), .BREADY({p}_bready), .ARVALID({p}_arvalid), .RREADY({p}_rready),
		.AWREADY({p}_awready), .WREADY({p}_wready), .BVALID({p}_bvalid), .ARREADY({p}_arready), .RVALID({p}_rvalid),
		.RDATA({p}_rdata), .BRESP({p}_bresp), .RRESP({p}_rresp), .busy({p}_busy), .rdata({p}_rd), .resp({p}_resp));"""
    sigs = "\n".join(f"\twire\t{p}_awvalid, {p}_awready, {p}_wvalid, {p}_wready, {p}_bvalid, {p}_bready,"
                     f" {p}_arvalid, {p}_arready, {p}_rvalid, {p}_rready, {p}_int, {p}_busy;\n"
                     f"\twire\t[1:0]\t{p}_bresp, {p}_rresp, {p}_resp;\n"
                     f"\twire\t[31:0]\t{p}_rdata, {p}_rd;\n"
                     f"\twire\t[{nout - 1}:0]\t{p}_gpio;\n"
                     f"\t(* anyseq *) wire\t{p}_awgo, {p}_wgo, {p}_argo, {p}_bgo, {p}_rgo;" for p in "ab")
    return f"""`default_nettype none
module teq_top(input wire clk);
	// reset for the first two clocks
	reg	[1:0]	age = 0;
	always @(posedge clk) if (age != 2'b11) age <= age + 1'b1;
	wire	rstn = age[1];

{sigs}
	// the sequencer: one transaction at a time, inputs change only while both IPs are idle
	(* anyseq *) wire		go, n_wr, gchg;
	(* anyseq *) wire	[4:0]	n_addr;
	(* anyseq *) wire	[31:0]	n_data;
	(* anyseq *) wire	[3:0]	n_strb;
	(* anyseq *) wire	[{gw - 1}:0]	n_gpio;
	reg		t_wr = 0, t_rd = 0;
	reg	[4:0]	t_addr = 0;
	reg	[31:0]	t_data = 0;
	reg	[3:0]	t_strb = 0;
	reg	[{gw - 1}:0]	gpio = 0;
	reg	[2:0]	settle = 0, idle = 0;
	wire	both_idle = !a_busy && !b_busy;
	wire	start = rstn && go && both_idle && settle >= {SETTLE} && !t_rd;
	always @(posedge clk) begin
		if (start) begin
			t_wr <= n_wr; t_rd <= !n_wr; t_addr <= n_addr; t_data <= n_data; t_strb <= n_strb;
		end
		if (rstn && both_idle && !start && !t_rd && gchg && n_gpio != gpio) begin
			gpio <= n_gpio; settle <= 0;
		end else if (settle != 3'b111)
			settle <= settle + 1'b1;
		if (both_idle && !start) begin
			if (idle != 3'b111) idle <= idle + 1'b1;
		end else
			idle <= 0;
		if (t_rd && both_idle && !start && idle != 0)
			t_rd <= 0;		// compared below, then cleared
	end

	axilgpio #(.C_AXI_ADDR_WIDTH(5), .OPT_SKIDBUFFER({a_opts[0]}), .OPT_LOWPOWER({a_opts[1]}),
		.NOUT({nout}), .NIN({nin}), .DEFAULT_OUTPUT({nout}'h{default_output & ((1 << nout) - 1):X}))
	a_ip({ports("a", "gpio")});

	{new_top} #(.C_AXI_ADDR_WIDTH(5), .OPT_SKIDBUFFER({b_opts[0]}), .OPT_LOWPOWER({b_opts[1]}))
	b_ip({ports("b", "gpio")});
{drv("a")}
{drv("b")}

	always @(*) if (rstn) begin
		// a finished read: the same data and response from both
		if (t_rd && both_idle && idle != 0) begin
			assert(a_rd == b_rd);
			assert(a_resp == b_resp);
		end
		// both idle: the same pins
		if (both_idle && idle >= 2) begin
			assert(a_gpio == b_gpio);
			assert(a_int == b_int);
		end
	end
	// the check is not vacuous
	always @(*) if (rstn) cover(t_rd && both_idle && idle != 0 && a_rd != 0 && t_addr[4:2] == 3'd5);
endmodule
"""


def check(nout, nin, default_output, a_opts, b_opts, depth=DEPTH, timeout=3600, mode="bmc", keep=None,
          new_files=None):
    """Run the miter for one parameter set. new_files: {name: text} of the new IP (mutation tests)."""
    d = tempfile.mkdtemp(prefix="teq_gpio_")
    try:
        files = new_files or GR.gen_files(nout, nin, default_output, "axilgpio_d9")
        for n, t in files.items():
            with open(os.path.join(d, n), "w", newline="\n") as fh:
                fh.write(t)
        with open(os.path.join(d, "teq_top.v"), "w", newline="\n") as fh:
            fh.write(DRIVER + miter(nout, nin, default_output, a_opts, b_opts, "axilgpio_d9"))
        shutil.copy(ORIG, d)
        shutil.copy(SKID, d)
        names = sorted(files) + ["axilgpio.v", "skidbuffer.v", "teq_top.v"]
        with open(os.path.join(d, "teq.sby"), "w", newline="\n") as fh:
            fh.write(f"""[options]
mode {mode}
depth {depth}
multiclock off

[engines]
smtbmc yices

[script]
read_verilog -sv {' '.join(n for n in names if n != 'teq_top.v')}
read_verilog -formal teq_top.v
prep -top teq_top

[files]
{chr(10).join(names)}
""")
        t = time.time()
        try:
            p = subprocess.run(["sby", "-f", "teq.sby"], cwd=d, capture_output=True, text=True, timeout=timeout)
            log = p.stdout + p.stderr
        except subprocess.TimeoutExpired as e:
            log = (e.stdout.decode() if isinstance(e.stdout, bytes) else (e.stdout or "")) + "\nTIMEOUT"
        status = "PASS" if re.search(r"DONE \(PASS", log) else \
            "FAIL" if re.search(r"DONE \(FAIL", log) else "ERROR"
        return {"ok": status == "PASS", "status": status, "seconds": time.time() - t, "log": log}
    finally:
        if keep:
            shutil.rmtree(keep, ignore_errors=True)
            shutil.copytree(d, keep)
        shutil.rmtree(d, ignore_errors=True)


def label(ps):
    nout, nin, dflt, a, b = ps
    return f"NOUT={nout} NIN={nin} DEFAULT=0x{dflt:X} axilgpio skid/lp={a[0]}/{a[1]} new skid/lp={b[0]}/{b[1]}"


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--depth", type=int, default=DEPTH)
    ap.add_argument("--mode", default="bmc")
    ap.add_argument("--only", type=int, default=None, help="index of one parameter set")
    ap.add_argument("--keep", default=None)
    a = ap.parse_args()
    sets = PARAM_SETS if a.only is None else [PARAM_SETS[a.only]]
    bad = 0
    for ps in sets:
        r = check(*ps, depth=a.depth, mode=a.mode, keep=a.keep)
        print(f"{label(ps)}: {r['status']} ({r['seconds']:.0f} s)", flush=True)
        if not r["ok"]:
            bad += 1
            print("\n".join(l for l in r["log"].splitlines() if "Assert" in l or "ERROR" in l or "rror" in l)[:3000])
    sys.exit(1 if bad else 0)
