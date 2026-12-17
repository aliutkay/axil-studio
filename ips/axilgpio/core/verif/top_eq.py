"""The GPIO AXI wrapper AXIL Studio generates (axil_studio/core/ipwrap.py: register block + core, VHDL)
equals the GPIO pilot's top (gpio_regspec.gen_top: generated Verilog register block + axilgpio_core.v),
which is proven equal to ZipCPU's axilgpio.v at the transaction level (teq_gpio.py).

Both get the same AXI and pin inputs every clock; reset is held for the first two clocks and may come
back at any time; every output is compared on each clock where reset is released now and was one clock
before (RDATA only while RVALID when OPT_LOWPOWER is off: the VHDL register block keeps unreset read
data, as allowed by RST-11). With NIN = 0 the generated wrapper has no i_gpio / o_int pins: the
pilot's o_int must then stay 0. Bounded (BMC), like the register block's own VHDL-vs-Verilog proof.

SymbiYosys with the GHDL plugin (oss-cad-suite). Run in WSL:
    tabbypy3 ips/axilgpio/core/verif/top_eq.py
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
CORE = os.path.dirname(HERE)
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(CORE)))
sys.path[:0] = [ROOT, CORE]

from axil_studio.core import axilgen as G       # noqa: E402
from axil_studio.core import ipwrap as W        # noqa: E402
import gpio_regspec as GR                       # noqa: E402

SKID_V = os.path.join(ROOT, "hdl", "v2005", "common", "skidbuffer.v")
SKID_VHD = os.path.join(ROOT, "hdl", "vhdl", "common", "skidbuffer.vhd")
CORE_V = os.path.join(CORE, "axilgpio_core.v")
DEFINITION = os.path.join(CORE, "axilgpio_regs.regspec.json")

# (NOUT, NIN, DEFAULT_OUTPUT, OPT_SKIDBUFFER, OPT_LOWPOWER): the pilot's proof sets, both bus options
SETS = [(30, 5, 0x1234, 1, 0), (30, 5, 0, 0, 1), (32, 0, 0xA5A5A5A5, 1, 1), (8, 32, 0xA5, 0, 0),
        (1, 1, 1, 1, 0)]
DEPTH = 12
AW = 5

AXI_IN = [("S_AXI_AWVALID", 1), ("S_AXI_AWADDR", AW), ("S_AXI_AWPROT", 3), ("S_AXI_WVALID", 1),
          ("S_AXI_WDATA", 32), ("S_AXI_WSTRB", 4), ("S_AXI_BREADY", 1), ("S_AXI_ARVALID", 1),
          ("S_AXI_ARADDR", AW), ("S_AXI_ARPROT", 3), ("S_AXI_RREADY", 1)]
AXI_OUT = [("S_AXI_AWREADY", 1), ("S_AXI_WREADY", 1), ("S_AXI_BVALID", 1), ("S_AXI_BRESP", 2),
           ("S_AXI_ARREADY", 1), ("S_AXI_RVALID", 1), ("S_AXI_RDATA", 32), ("S_AXI_RRESP", 2)]


def definition():
    with open(DEFINITION, encoding="utf-8") as fh:
        return json.load(fh)


def miter(nout, nin, lowpower):
    vec = lambda w: f"[{w - 1}:0] " if w > 1 else ""
    ins = AXI_IN + [("i_gpio", max(nin, 1))]
    L = ["`default_nettype none", "module miter(input wire S_AXI_ACLK, input wire S_AXI_ARESETN,",
         ",\n".join(f"\tinput wire {vec(w)}{n}" for n, w in ins) + ");"]
    outs = AXI_OUT + [("o_gpio", nout), ("o_int", 1)]
    for n, w in outs:
        L.append(f"\twire {vec(w)}g_{n}, v_{n};")
    gold = [".S_AXI_ACLK(S_AXI_ACLK)", ".S_AXI_ARESETN(S_AXI_ARESETN)"] + [f".{n}({n})" for n, _ in ins] \
        + [f".{n}(g_{n})" for n, _ in outs]
    gate = [".S_AXI_ACLK(S_AXI_ACLK)", ".S_AXI_ARESETN(S_AXI_ARESETN)"] + [f".{n}({n})" for n, _ in AXI_IN] \
        + [f".{n}(v_{n})" for n, _ in AXI_OUT] + [".o_gpio(v_o_gpio)"]
    if nin:
        gate += [".i_gpio(i_gpio)", ".o_int(v_o_int)"]
    else:
        L.append("\tassign v_o_int = 1'b0;")
    L += [f"\tgold_top u_g({', '.join(gold)});", f"\tgate_top u_v({', '.join(gate)});",
          "\treg [1:0] age = 0;", "\treg past_rstn = 0;",
          "\talways @(posedge S_AXI_ACLK) begin",
          "\t\tif (age != 2'b11) age <= age + 1'b1;",
          "\t\tpast_rstn <= S_AXI_ARESETN;",
          "\tend",
          "\talways @(*) if (age < 2) assume(!S_AXI_ARESETN);",
          "\talways @(*) if (age >= 2 && S_AXI_ARESETN && past_rstn) begin"]
    for n, _ in outs:
        if n == "S_AXI_RDATA" and not lowpower:
            L.append(f"\t\tif (g_S_AXI_RVALID) assert(g_{n} == v_{n});")
        else:
            L.append(f"\t\tassert(g_{n} == v_{n});")
    L += ["\tend", "endmodule", ""]
    return "\n".join(L)


def check(nout, nin, dflt, skid, lowpower, depth=DEPTH, top_text=None, timeout=1800):
    """{"ok", "status", "seconds", "log"} for one set; top_text: a mutated wrapper VHDL."""
    inst = W.build(definition(), {"NOUT": nout, "NIN": nin, "DEFAULT_OUTPUT": dflt}, "gpio_ip", CORE)
    if not inst.ok:
        return {"ok": False, "status": "ERROR", "seconds": 0, "log": "\n".join(inst.errors)}
    d = tempfile.mkdtemp(prefix="gpio_top_eq_")
    try:
        files = {
            "gold.v": G.gen_verilog(GR.gpio_spec(nout, nin, dflt, "gold_regs"))
            + GR.gen_top(nout, nin, "gold_ip", "gold_regs"),
            "gate_regs.vhd": inst.regs_vhdl,
            "gate_top.vhd": top_text if top_text is not None else inst.top_vhdl,
            "miter.v": miter(nout, nin, lowpower),
        }
        for name, text in files.items():
            with open(os.path.join(d, name), "w", newline="\n") as fh:
                fh.write(text)
        shutil.copy(SKID_V, os.path.join(d, "skidbuffer.v"))
        shutil.copy(SKID_VHD, os.path.join(d, "skidbuffer.vhd"))
        shutil.copy(CORE_V, os.path.join(d, "axilgpio_core.v"))
        core_vhd = [os.path.basename(s) for s in inst.core_sources]
        for s in inst.core_sources:
            shutil.copy(s, os.path.join(d, os.path.basename(s)))
        b = lambda x: "true" if x else "false"
        script = f"""[options]
mode bmc
depth {depth}
multiclock off

[engines]
smtbmc yices

[script]
plugin -i ghdl
read_verilog skidbuffer.v axilgpio_core.v gold.v
chparam -set C_AXI_ADDR_WIDTH {AW} -set OPT_SKIDBUFFER {skid} -set OPT_LOWPOWER {lowpower} gold_ip
prep -top gold_ip
flatten
rename gold_ip gold_top
design -stash golddes
ghdl --std=93c -gC_AXI_ADDR_WIDTH={AW} -gOPT_SKIDBUFFER={b(skid)} -gOPT_LOWPOWER={b(lowpower)} skidbuffer.vhd {' '.join(core_vhd)} gate_regs.vhd gate_top.vhd -e gpio_ip
prep -top gpio_ip
flatten
rename gpio_ip gate_top
design -stash gatedes
read_verilog -formal miter.v
design -copy-from golddes -as gold_top gold_top
design -copy-from gatedes -as gate_top gate_top
prep -top miter

[files]
{chr(10).join(list(files) + ["skidbuffer.v", "skidbuffer.vhd", "axilgpio_core.v"] + core_vhd)}
"""
        with open(os.path.join(d, "eq.sby"), "w", newline="\n") as fh:
            fh.write(script)
        t = time.time()
        try:
            p = subprocess.run(["sby", "-f", "eq.sby"], cwd=d, capture_output=True, text=True, timeout=timeout)
            log = p.stdout + p.stderr
        except subprocess.TimeoutExpired:
            log = "TIMEOUT"
        status = "PASS" if re.search(r"DONE \(PASS", log) else "FAIL" if re.search(r"DONE \(FAIL", log) else "ERROR"
        return {"ok": status == "PASS", "status": status, "seconds": time.time() - t, "log": log}
    finally:
        shutil.rmtree(d, ignore_errors=True)


def main():
    bad = 0
    for s in SETS:
        r = check(*s)
        print(f"NOUT={s[0]} NIN={s[1]} DEFAULT=0x{s[2]:X} SKID={s[3]} LP={s[4]}: {r['status']} "
              f"({r['seconds']:.0f} s)", flush=True)
        if not r["ok"]:
            bad += 1
            print(r["log"][-2500:])
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
