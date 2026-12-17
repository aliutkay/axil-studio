"""Equivalence of axilgen's VHDL output with its Verilog output (roadmap 3.3).

The Verilog output (gen_verilog) is proven by V5 (scripts/axilgen_v5.py); the VHDL output (gen_vhdl,
axil_studio/core/axilgen_vhdl.py) is generated in the new reset style (asynchronous active-low reset,
no initial values, read data not reset unless OPT_LOWPOWER). This check proves the two equal clock by
clock once reset is released, as V3 does for a hand-refactored file:

- the same inputs drive both every clock (AXI and IP side, all free);
- reset is held for the first two clocks and may come back at any time;
- every output is compared on every clock where reset is released now and was released one clock
  before; S_AXI_RDATA only while S_AXI_RVALID when OPT_LOWPOWER is off (the VHDL read data register is
  then not reset, so it means nothing until the first read);
- the Verilog 2-FF input synchronizers (RO fields with sync) have no reset while the VHDL ones reset
  to 0 (intended): the synchronized inputs are assumed 0 during reset, in the two clocks before reset
  is asserted and in the first two clocks after its release, so both hold the same data afterwards.

SymbiYosys with the GHDL plugin (oss-cad-suite). Run in WSL:
    tabbypy3 scripts/axilgen_vhdl_eq.py [map ...] [--mode prove|bmc] [--depth N]
"""

import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from axil_studio.core import axilgen as G          # noqa: E402

SKID_V = os.path.join(ROOT, "hdl", "v2005", "common", "skidbuffer.v")
SKID_VHD = os.path.join(ROOT, "hdl", "vhdl", "common", "skidbuffer.vhd")
DEPTH = 16
# (depth without, depth with OPT_SKIDBUFFER) where 16 clocks exceed 30 minutes per run
DEPTHS = {"sparse": (16, 12), "wide": (16, 8), "trig": (10, 8)}


def depth_for(name, skid):
    return DEPTHS.get(name, (DEPTH, DEPTH))[1 if skid else 0]
MATRIX = [(0, 0, 0), (0, 1, 2), (1, 0, 1), (1, 1, 0)]       # (skid, lowpower, extra address bits)

AXI_IN = [("S_AXI_AWVALID", 1), ("S_AXI_AWADDR", "AW"), ("S_AXI_AWPROT", 3), ("S_AXI_WVALID", 1),
          ("S_AXI_WDATA", 32), ("S_AXI_WSTRB", 4), ("S_AXI_BREADY", 1), ("S_AXI_ARVALID", 1),
          ("S_AXI_ARADDR", "AW"), ("S_AXI_ARPROT", 3), ("S_AXI_RREADY", 1)]
AXI_OUT = [("S_AXI_AWREADY", 1), ("S_AXI_WREADY", 1), ("S_AXI_BVALID", 1), ("S_AXI_BRESP", 2),
           ("S_AXI_ARREADY", 1), ("S_AXI_RVALID", 1), ("S_AXI_RDATA", 32), ("S_AXI_RRESP", 2)]


def ports(spec, aw):
    """(inputs, outputs): lists of (name, width) besides clock and reset."""
    ins = [(n, aw if w == "AW" else w) for n, w in AXI_IN]
    outs = list(AXI_OUT)
    for d, w, n, _ in G._user_ports(spec):
        (outs if d == "output" else ins).append((n, w))
    return ins, outs


def sync_ports(spec):
    """IP-side inputs that pass through a 2-FF synchronizer (RO fields with sync)."""
    return [f"i_{G.fbase(r, f)}" for r in spec.regs if not (r.alias or r.external)
            for f in r.fields if f.kind == "RO" and f.sync]


def miter(spec, aw, lowpower):
    ins, outs = ports(spec, aw)
    vec = lambda w: f"[{w - 1}:0] " if w > 1 else ""
    L = ["`default_nettype none", "module miter(input wire S_AXI_ACLK, input wire S_AXI_ARESETN,"]
    L.append(",\n".join(f"\tinput wire {vec(w)}{n}" for n, w in ins) + ");")
    for n, w in outs:
        L.append(f"\twire {vec(w)}g_{n}, v_{n};")
    for side, mod in (("g", "gold_top"), ("v", "gate_top")):
        conns = [".S_AXI_ACLK(S_AXI_ACLK)", ".S_AXI_ARESETN(S_AXI_ARESETN)"]
        conns += [f".{n}({n})" for n, _ in ins] + [f".{n}({side}_{n})" for n, _ in outs]
        L.append(f"\t{mod} u_{side}(" + ", ".join(conns) + ");")
    L += ["\treg [1:0] age = 0;",
          "\treg past_rstn = 0;",
          "\treg [1:0] run = 0;",
          "\talways @(posedge S_AXI_ACLK) begin",
          "\t\tif (age != 2'b11) age <= age + 1'b1;",
          "\t\tpast_rstn <= S_AXI_ARESETN;",
          "\t\tif (!S_AXI_ARESETN) run <= 0;",
          "\t\telse if (run != 2'b11) run <= run + 1'b1;",
          "\tend"]
    syncs = sync_ports(spec)
    if syncs:
        # the Verilog 2-FF input synchronizers have no reset, the VHDL ones reset to 0: compare under
        # the assumption that the synchronized inputs are 0 during reset, in the two clocks before it
        # and in the first two clocks after it, so both synchronizers hold the same data afterwards
        L += ["\twire sync_idle = ({" + ", ".join(syncs) + "} == 0);",
              "\treg [1:0] quiet = 0;",
              "\talways @(posedge S_AXI_ACLK)",
              "\t\tif (!sync_idle) quiet <= 0; else if (quiet != 2'b11) quiet <= quiet + 1'b1;",
              "\talways @(*) if (!S_AXI_ARESETN || run < 2) assume(sync_idle);",
              "\talways @(*) if (age >= 2 && !S_AXI_ARESETN && past_rstn) assume(quiet >= 2);"]
    L += ["\talways @(*) if (age < 2) assume(!S_AXI_ARESETN);",
          "\talways @(*) if (age >= 2 && S_AXI_ARESETN && past_rstn) begin"]
    for n, _ in outs:
        if n == "S_AXI_RDATA" and not lowpower:
            L.append(f"\t\tif (g_S_AXI_RVALID) assert(g_{n} == v_{n});")
        else:
            L.append(f"\t\tassert(g_{n} == v_{n});")
    L += ["\tend", "endmodule", ""]
    return "\n".join(L)


def check(spec, skid=0, lowpower=0, extra_aw=0, depth=DEPTH, mode="bmc", vhdl_text=None, timeout=1800,
          keep=None):
    """Prove gen_vhdl(spec) equal to gen_verilog(spec) for one parameter set. vhdl_text: VHDL to use
    instead of gen_vhdl's (mutation tests). Returns dict(ok, status, seconds, log)."""
    from axil_studio.core import axilgen_vhdl as GV
    aw = spec.min_addr_width + extra_aw
    m = spec.module
    d = tempfile.mkdtemp(prefix="axilgen_veq_")
    try:
        with open(os.path.join(d, "gold.v"), "w", newline="\n") as fh:
            fh.write(G.gen_verilog(spec))
        with open(os.path.join(d, "gate.vhd"), "w", newline="\n") as fh:
            fh.write(vhdl_text if vhdl_text is not None else GV.gen_vhdl(spec))
        with open(os.path.join(d, "miter.v"), "w", newline="\n") as fh:
            fh.write(miter(spec, aw, lowpower))
        shutil.copy(SKID_V, os.path.join(d, "skidbuffer.v"))
        shutil.copy(SKID_VHD, os.path.join(d, "skidbuffer.vhd"))
        b = lambda x: "true" if x else "false"
        script = f"""[options]
mode {mode}
depth {depth}
multiclock off

[engines]
smtbmc yices

[script]
plugin -i ghdl
read_verilog skidbuffer.v gold.v
chparam -set C_AXI_ADDR_WIDTH {aw} -set OPT_SKIDBUFFER {skid} -set OPT_LOWPOWER {lowpower} {m}
prep -top {m}
flatten
rename {m} gold_top
design -stash golddes
ghdl --std=93c -gC_AXI_ADDR_WIDTH={aw} -gOPT_SKIDBUFFER={b(skid)} -gOPT_LOWPOWER={b(lowpower)} skidbuffer.vhd gate.vhd -e {m}
prep -top {m}
flatten
rename {m} gate_top
design -stash gatedes
read_verilog -formal miter.v
design -copy-from golddes -as gold_top gold_top
design -copy-from gatedes -as gate_top gate_top
prep -top miter

[files]
gold.v
gate.vhd
miter.v
skidbuffer.v
skidbuffer.vhd
"""
        with open(os.path.join(d, "veq.sby"), "w", newline="\n") as fh:
            fh.write(script)
        t = time.time()
        try:
            p = subprocess.run(["sby", "-f", "veq.sby"], cwd=d, capture_output=True, text=True, timeout=timeout)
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


def label(skid, lowpower, extra_aw):
    return f"OPT_SKIDBUFFER={skid} OPT_LOWPOWER={lowpower} +{extra_aw} address bits"


def main(argv):
    import axilgen_v5 as V5
    ap = argparse.ArgumentParser()
    ap.add_argument("maps", nargs="*")
    ap.add_argument("--mode", default="bmc")
    ap.add_argument("--depth", type=int, default=None)
    ap.add_argument("--keep", default=None)
    a = ap.parse_args(argv)
    bad = 0
    for name in a.maps or list(V5.SPECS):
        for skid, lp, ex in MATRIX:
            r = check(V5.SPECS[name], skid, lp, ex, a.depth or depth_for(name, skid), a.mode, keep=a.keep)
            print(f"{name} {label(skid, lp, ex)}: {r['status']} ({r['seconds']:.0f} s)", flush=True)
            if not r["ok"]:
                bad += 1
                print("\n".join(l for l in r["log"].splitlines()
                                if "ssert" in l or "ERROR" in l or "rror" in l)[-3000:], flush=True)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
