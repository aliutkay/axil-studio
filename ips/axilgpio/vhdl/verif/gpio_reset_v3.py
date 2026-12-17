#!/usr/bin/env python3
"""V3: prove the reset-refactored GPIO VHDL equal to the 1:1 translation (../ref/).

    python3 ips/axilgpio/vhdl/verif/gpio_reset_v3.py          # every parameter set
    python3 ips/axilgpio/vhdl/verif/gpio_reset_v3.py 1        # one parameter set by index

Roadmap step 2.2, docs/RESET_STANDARD.md. Thin wrapper over `scripts/hdlproof.py` check_v3:
after a hard reset of at least two clocks (RST-03), and around any later reset, every output of
the refactored module equals the 1:1 module in `ref/` on every clock. S_AXI_RDATA from
axil_read_data (not reset when OPT_LOWPOWER is false, RST-11) is compared while S_AXI_RVALID is
high.

Needs Yosys with the GHDL plugin (`yosys -m ghdl`). Exit code 0 = every proof passed.
"""
import importlib.util
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
VHDL_DIR = os.path.dirname(HERE)
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(VHDL_DIR)))
REF = os.path.join(VHDL_DIR, "ref")
UART_VHDL = os.path.join(ROOT, "ips", "uart", "vhdl")
COMMON = os.path.join(ROOT, "hdl", "vhdl", "common")
SCRIPTS = os.path.join(ROOT, "scripts")
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)

import hdlproof  # noqa: E402

_equiv_spec = importlib.util.spec_from_file_location("axilgpio_equiv", os.path.join(HERE, "equiv.py"))
equiv = importlib.util.module_from_spec(_equiv_spec)
_equiv_spec.loader.exec_module(equiv)

GOLD = [os.path.join(UART_VHDL, "ref", "skidbuffer.vhd"), os.path.join(REF, "axilgpio.vhd")]
GATE = [os.path.join(COMMON, "skidbuffer.vhd"), os.path.join(VHDL_DIR, "axilgpio.vhd")]
PARAMS = equiv.PARAMS

# None = full proof (temporal induction); an integer or per-set dict = bounded proof of that
# many clocks after reset (roadmap principle 6, decision D6).
# Full induction does not converge on axilgpio because axilwskid.r_data (with OPT_SKIDBUFFER)
# and r_mask (with NIN > 0) can hold arbitrary pre-reset state unobserved for arbitrarily many
# clocks before being read or applied. Bounded proofs from reset cover the 6-clock CDC /
# edge-detect / interrupt / AXI read pipeline, write / W1C paths, and mid-operation reset.
DEPTH = {
    0: 12,   # defaults (NOUT=30, NIN=5)
    1: 8,    # NOUT=32, NIN=32
    2: 16,   # NOUT=8, NIN=0
    3: 16,   # NOUT=1, NIN=1, OPT_SKIDBUFFER=0
    4: 10,   # NOUT=12, NIN=9, OPT_LOWPOWER=1
    5: 16,   # NOUT=17, NIN=20, OPT_SKIDBUFFER=0, OPT_LOWPOWER=1, AW=8
}


def depth(p):
    if isinstance(DEPTH, dict):
        return DEPTH[PARAMS.index(p)]
    return DEPTH


def qualify(p):
    """Datapath output S_AXI_RDATA (not reset when OPT_LOWPOWER is false, RST-11): compare while valid."""
    opt_lp = bool(p.get("OPT_LOWPOWER", (0,))[0])
    return None if opt_lp else {"S_AXI_RDATA": "S_AXI_RVALID"}


def check(p, gate=None, timeout=600, synth=True, maxsteps_override=None):
    """V3 for one parameter set. `gate` overrides the refactored file list."""
    kw = dict(clk="S_AXI_ACLK", reset="S_AXI_ARESETN", reset_active=0)
    q = qualify(p)
    if q:
        kw["qualify"] = q
    d = depth(p) if maxsteps_override is None else maxsteps_override
    if d is not None:
        kw.update(baseonly=True, maxsteps=d)
    r = hdlproof.check_v3(
        "axilgpio",
        GOLD,
        gate or GATE,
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
    """Arguments: parameter set indices (0..len(PARAMS)-1); none = every set."""
    indices = [int(a) for a in argv] if argv else list(range(len(PARAMS)))
    bad = 0
    for i in indices:
        p = PARAMS[i]
        label = hdlproof.format_label(p) or "defaults"
        t = time.time()
        r = check(p)
        res = " | ".join(
            f"{tg}: LUT {r.get('gold_' + tg, {}).get('LUT')}->{r.get('gate_' + tg, {}).get('LUT')}"
            f" CARRY {r.get('gold_' + tg, {}).get('CARRY')}->{r.get('gate_' + tg, {}).get('CARRY')}"
            f" FF {r.get('gold_' + tg, {}).get('FF')}->{r.get('gate_' + tg, {}).get('FF')}"
            f" RAM {r.get('gold_' + tg, {}).get('RAM')}->{r.get('gate_' + tg, {}).get('RAM')}"
            for tg in hdlproof.DEFAULT_TARGETS
        )
        print(
            f"[{i}] {label}: {status(r)} ({time.time() - t:.1f} s) | {res}",
            flush=True,
        )
        if not r["ok"]:
            print(r["log"][-2000:], flush=True)
        bad += not r["ok"]
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
