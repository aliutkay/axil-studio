#!/usr/bin/env python3
"""V3: prove the reset-refactored interconnect VHDL equal to the 1:1 translation (../ref/).

    python3 hdl/vhdl/interconnect/verif/xbar_reset_v3.py                  # every module, every parameter set
    python3 hdl/vhdl/interconnect/verif/xbar_reset_v3.py addrdecode       # one module
    python3 hdl/vhdl/interconnect/verif/xbar_reset_v3.py axilxbar:1       # one parameter set

Roadmap step 3.1, docs/RESET_STANDARD.md. Thin wrapper over `scripts/hdlproof.py` check_v3:
after a hard reset of at least two clocks (RST-03), and around any later reset, every output of
the refactored module equals the 1:1 module in `../ref/` on every clock. Datapath outputs from
registers that are not reset when OPT_LOWPOWER is false (RST-11) are compared while their valid
output is high.

Needs Yosys with the GHDL plugin (`yosys -m ghdl`). Exit code 0 = every proof passed.
"""
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
BLOCK = os.path.dirname(HERE)
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(BLOCK)))
REF = os.path.join(BLOCK, "ref")
UART_VHDL = os.path.join(ROOT, "ips", "uart", "vhdl")
COMMON = os.path.join(ROOT, "hdl", "vhdl", "common")
SCRIPTS = os.path.join(ROOT, "scripts")
for _p in (HERE, SCRIPTS):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import equiv_addrdecode  # noqa: E402
import equiv_axilxbar  # noqa: E402
import hdlproof  # noqa: E402

MODULES = {
    "addrdecode": dict(
        params=equiv_addrdecode.PARAMS,
        names=equiv_addrdecode.PARAM_NAMES,
    ),
    "axilxbar": dict(
        params=equiv_axilxbar.PARAMS,
        names=equiv_axilxbar.PARAM_NAMES,
    ),
}

# None = full proof (temporal induction); an integer or per-set dict = bounded proof of that
# many clocks after reset (roadmap principle 6, decision D6).
# addrdecode closes cleanly by full induction on all 8 sets.
# axilxbar induction reaches length >= 20 (~960k SAT vars) without converging; bounded proof from
# reset (10 / 8 / 7 / 6 / 5 clocks by crossbar size) covers full crossbar read/write latency,
# linger, arbitration switch, and mid-operation reset.
DEPTH = {
    "addrdecode": None,
    "axilxbar": {
        "defaults": 5,     # 6 clocks exceed the 900 s limit (NM 4 x NS 8, 32-bit); 5 closes in ~560 s
        "m1_s1_default_map": 10,
        "m1_s2_unmapped_lp": 10,
        "m2_s1_masked_linger": 10,
        "m2_s2_default_s0_nolp": 8,
        "m2_s3_unmapped_lp": 7,
        "m3_s2_nonpow2_m": 7,
        "m2_s4_wide_32b": 6,
        "m4_s4_nolp": 6,
    },
}


def gold_files(top):
    if top == "addrdecode":
        return [os.path.join(REF, "addrdecode.vhd")]
    if top == "axilxbar":
        return [
            os.path.join(UART_VHDL, "ref", "skidbuffer.vhd"),
            os.path.join(REF, "addrdecode.vhd"),
            os.path.join(REF, "axilxbar.vhd"),
        ]
    raise KeyError(top)


def gate_files(top):
    if top == "addrdecode":
        return [os.path.join(BLOCK, "addrdecode.vhd")]
    if top == "axilxbar":
        return [
            os.path.join(COMMON, "skidbuffer.vhd"),
            os.path.join(BLOCK, "addrdecode.vhd"),
            os.path.join(BLOCK, "axilxbar.vhd"),
        ]
    raise KeyError(top)


def qualify(top, p):
    """Datapath outputs (not reset when OPT_LOWPOWER is false, RST-11): compare while valid."""
    if top == "addrdecode":
        opt_reg = bool(p.get("OPT_REGISTERED", (0,))[0])
        opt_lp = bool(p.get("OPT_LOWPOWER", (0,))[0])
        if opt_reg and not opt_lp:
            return {"o_addr": "o_valid", "o_data": "o_valid"}
        return None
    if top == "axilxbar":
        opt_lp = bool(p.get("OPT_LOWPOWER", (1,))[0])
        if not opt_lp:
            return {
                "M_AXI_AWADDR": "M_AXI_AWVALID",
                "M_AXI_AWPROT": "M_AXI_AWVALID",
                "M_AXI_WDATA": "M_AXI_WVALID",
                "M_AXI_WSTRB": "M_AXI_WVALID",
                "M_AXI_ARADDR": "M_AXI_ARVALID",
                "M_AXI_ARPROT": "M_AXI_ARVALID",
                "S_AXI_BRESP": "S_AXI_BVALID",
                "S_AXI_RDATA": "S_AXI_RVALID",
                "S_AXI_RRESP": "S_AXI_RVALID",
            }
        return None
    return None


def depth(top, p):
    d = DEPTH[top]
    if isinstance(d, dict):
        idx = MODULES[top]["params"].index(p)
        return d.get(MODULES[top]["names"][idx])
    return d


def check(top, p, gate=None, timeout=900, synth=True, maxsteps_override=None):
    """V3 for one module and parameter set. `gate` overrides the refactored file list."""
    if top == "addrdecode":
        kw = dict(clk="i_clk", reset="rst_n", gold_reset="i_reset", gate_soft_reset=None)
    elif top == "axilxbar":
        kw = dict(clk="S_AXI_ACLK", reset="S_AXI_ARESETN", reset_active=0)
    else:
        raise KeyError(top)
    q = qualify(top, p)
    if q:
        kw["qualify"] = q
    d = depth(top, p) if maxsteps_override is None else maxsteps_override
    if d is not None:
        kw.update(baseonly=True, maxsteps=d)
    r = hdlproof.check_v3(
        top,
        gold_files(top),
        gate or gate_files(top),
        p,
        synth=synth,
        timeout=timeout,
        **kw,
    )
    r["depth"] = d
    return r


def status(r):
    if not r["ok"]:
        return "FAILED"
    return "PROVEN" if r["depth"] is None else f"BOUNDED({r['depth']})"


def main(argv):
    """Arguments: module names (all sets) or `module:index` (one set); none = everything."""
    jobs = []
    for a in argv or list(MODULES):
        top, _, idx = a.partition(":")
        sets = MODULES[top]["params"]
        names = MODULES[top]["names"]
        if idx:
            i = int(idx)
            jobs.append((top, names[i], sets[i]))
        else:
            jobs.extend((top, names[i], sets[i]) for i in range(len(sets)))
    bad = 0
    for top, name, p in jobs:
        t = time.time()
        r = check(top, p)
        res = " | ".join(
            f"{tg}: LUT {r.get('gold_' + tg, {}).get('LUT')}->{r.get('gate_' + tg, {}).get('LUT')}"
            f" CARRY {r.get('gold_' + tg, {}).get('CARRY')}->{r.get('gate_' + tg, {}).get('CARRY')}"
            f" FF {r.get('gold_' + tg, {}).get('FF')}->{r.get('gate_' + tg, {}).get('FF')}"
            f" RAM {r.get('gold_' + tg, {}).get('RAM')}->{r.get('gate_' + tg, {}).get('RAM')}"
            for tg in hdlproof.DEFAULT_TARGETS
        )
        print(
            f"{top} {name}: {status(r)} ({time.time() - t:.1f} s) | {res}",
            flush=True,
        )
        if not r["ok"]:
            print(r["log"][-2000:], flush=True)
        bad += not r["ok"]
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
