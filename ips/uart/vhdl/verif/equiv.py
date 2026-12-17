#!/usr/bin/env python3
"""Prove that the VHDL-93 translation of the uart IP behaves exactly like the Verilog original.

    python3 ips/uart/vhdl/verif/equiv.py              # every module, every parameter set
    python3 ips/uart/vhdl/verif/equiv.py txuart_v2    # one module
    python3 ips/uart/vhdl/verif/equiv.py --sweep ips/uart/vhdl/reports/sweep.log --resume --jobs 2

Thin wrapper over `scripts/hdlproof.py` (V1 equivalence + V2 parallel resumable sweep). V1 / V2
prove the 1:1 translation in `../ref/` (synchronous reset, initial values as in the Verilog); the
reset-refactored files in `ips/uart/vhdl/` (and `hdl/vhdl/common/skidbuffer.vhd`) are proven equal
to `../ref/` after reset by V3 (`tests/test_uart_reset.py`).
Needs Yosys with the GHDL plugin (`yosys -m ghdl`). Exit code 0 = every proof passed.
"""
import functools
import os
import random
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
VHDL = os.path.dirname(HERE)
IP = os.path.dirname(VHDL)
ROOT = os.path.dirname(os.path.dirname(IP))
V = os.path.join(ROOT, "hdl", "v2005")
SCRIPTS = os.path.join(ROOT, "scripts")
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)

import hdlproof  # noqa: E402
from hdlproof import B, N, U  # noqa: E402


def _v(*names):
    out = []
    for n in names:
        out.append(os.path.join(IP, "hdl", n) if os.path.exists(os.path.join(IP, "hdl", n))
                   else os.path.join(V, "wbuart32", n) if os.path.exists(os.path.join(V, "wbuart32", n))
                   else os.path.join(V, "common", n))
    return out


REF = os.path.join(VHDL, "ref")


def _h(*names):
    return [os.path.join(REF, n) for n in names]


MODULES = {
    "uart_phy_adapter": dict(
        verilog=_v("uart_phy_adapter.v"), vhdl=_h("uart_phy_adapter.vhd"),
        params=[
            {},
            {"HAS_TX": B(0), "HAS_RX": B(1), "HAS_DE": B(0), "HAS_RE": B(0), "HAS_FLOW": B(1),
             "DEF_CTRL": U(0xFF, 32), "DEF_TIMING": U(0x0001_0000, 32)},
            {"HAS_TX": B(1), "HAS_RX": B(0), "HAS_DE": B(1), "HAS_RE": B(1),
             "DEF_CTRL": U(0x8000_00CF, 32), "DEF_TIMING": U(0, 32)},
        ]),
    "txuart_v2": dict(
        verilog=_v("txuart_v2.v"), vhdl=_h("txuart_v2.vhd"),
        params=[{}, {"INITIAL_SETUP": U(0x4000_01B2, 31)}, {"INITIAL_SETUP": U(0x3F00_0010, 31)}]),
    "rxuart": dict(
        verilog=_v("rxuart.v"), vhdl=_h("rxuart.vhd"),
        params=[{}, {"INITIAL_SETUP": U(0x4000_01B2, 31)}, {"INITIAL_SETUP": U(0x3F00_0010, 31)}]),
    "ufifo": dict(
        verilog=_v("ufifo.v"), vhdl=_h("ufifo.vhd"),
        params=[{"BW": N(10), "LGFLEN": N(4), "RXFIFO": B(1)}, {"BW": N(8), "LGFLEN": N(4), "RXFIFO": B(0)},
                {"BW": N(10), "LGFLEN": N(2), "RXFIFO": B(1)}, {"BW": N(8), "LGFLEN": N(5), "RXFIFO": B(0)}]),
    "axiluart_v2": dict(
        verilog=_v("axiluart_v2.v", "txuart_v2.v", "rxuart.v", "ufifo.v", "skidbuffer.v"),
        vhdl=_h("skidbuffer.vhd", "ufifo.vhd", "rxuart.vhd", "txuart_v2.vhd", "axiluart_v2.vhd"),
        params=[{"INITIAL_SETUP": U(434, 31), "LGFLEN": N(4), "HARDWARE_FLOW_CONTROL_PRESENT": B(0)},
                {"INITIAL_SETUP": U(0x4000_01B2, 31), "LGFLEN": N(5), "HARDWARE_FLOW_CONTROL_PRESENT": B(1)},
                {"INITIAL_SETUP": U(25, 31), "LGFLEN": N(4), "HARDWARE_FLOW_CONTROL_PRESENT": B(1),
                 "OPT_SKIDBUFFER": B(1), "OPT_LOWPOWER": B(1)}]),
    "skidbuffer": dict(
        verilog=_v("skidbuffer.v"), vhdl=_h("skidbuffer.vhd"),
        params=[{"DW": N(8), "OPT_OUTREG": B(o), "OPT_LOWPOWER": B(l), "OPT_PASSTHROUGH": B(p)}
                for o in (0, 1) for l in (0, 1) for p in (0, 1)]),
    "axiluart_phy": dict(
        verilog=_v("axiluart_phy.v", "uart_phy_adapter.v", "axiluart_v2.v", "txuart_v2.v", "rxuart.v",
                   "ufifo.v", "skidbuffer.v"),
        vhdl=_h("skidbuffer.vhd", "ufifo.vhd", "rxuart.vhd", "txuart_v2.vhd", "axiluart_v2.vhd",
                "uart_phy_adapter.vhd", "axiluart_phy.vhd"),
        params=[{},
                {"INITIAL_SETUP": U(0x4000_0010, 31), "LGFLEN": N(5), "HAS_FLOW": B(1),
                 "DEF_CTRL": U(0x8000_00CF, 32), "DEF_TIMING": U(0x0001_0002, 32)},
                {"INITIAL_SETUP": U(0x3700_0008, 31), "LGFLEN": N(2), "HAS_TX": B(0), "HAS_DE": B(0),
                 "HAS_RE": B(0), "DEF_CTRL": U(0xFF, 32), "DEF_TIMING": U(0, 32)},
                {"LGFLEN": N(6), "HAS_RX": B(0), "HAS_FLOW": B(1), "DEF_CTRL": U(0x46, 32)}]),
}


def check(top, params, synth=True):
    """Prove one module with one parameter set; returns dict(ok, proven, unproven, inits, gold, gate, log)."""
    mod = MODULES[top]
    return hdlproof.check_v1(top, mod["verilog"], mod["vhdl"], params, synth=synth)


def main(tops=None):
    failed = []
    for top in tops or MODULES:
        for params in MODULES[top]["params"]:
            r = check(top, params)
            label = ", ".join(f"{k}={v[0]:#x}" if isinstance(v[0], int) and v[0] > 9 else f"{k}={v[0]}"
                              for k, v in params.items()) or "defaults"
            print(f"{top} [{label}]: {'PROVEN' if r['ok'] else 'FAILED'} - {r['proven']} proven, "
                  f"{r['unproven']} unproven" + (f", initial values differ: {r['inits']}" if r["inits"] else ""))
            if r["gold"]:
                keys = ("LUT", "FF", "CARRY", "RAM")
                for t in hdlproof.DEFAULT_TARGETS:
                    print(f"    {t:9} Verilog " + "  ".join(f"{k} {r['gold_' + t].get(k, 0)}" for k in keys))
                    print(f"    {t:9} VHDL    " + "  ".join(f"{k} {r['gate_' + t].get(k, 0)}" for k in keys))
            if not r["ok"]:
                failed.append(f"{top} [{label}]")
                print(r["log"][-3000:])
    print("uart VHDL equivalence:", "PASSED" if not failed else "FAILED " + "; ".join(failed))
    return 1 if failed else 0


# Full sweep of axiluart_phy: every LGFLEN the generator offers (FIFO 4 .. 1024) times every
# HAS_TX / HAS_RX / HAS_DE / HAS_RE / HAS_FLOW combination. The 31/32-bit reset values cannot all
# be enumerated; each set gets its own: the generator's line presets for DEF_CTRL, generator-style
# INITIAL_SETUP words (data bits, parity, stop bits, flow bit 30, divider) and seeded random values,
# so that every bit of the three words is 0 in some sets and 1 in others.
PRESETS = (0xC0, 0xC1, 0xC2, 0xC6, 0xCE)


def sweep_sets(seed=1):
    rnd = random.Random(seed)
    out = []
    for lg in range(2, 11):
        for k in range(32):
            tx, rx, de, re_, fl = ((k >> b) & 1 for b in range(5))
            n = len(out)
            if n % 3 == 0:          # as the generator writes them
                setup = (rnd.randrange(2, 1 << 24) | rnd.randrange(4) << 28 | rnd.randrange(2) << 27
                         | rnd.randrange(8) << 24 | (not fl) << 30)
                ctrl = PRESETS[n % 5] & ~(0 if tx else 0x40) & ~(0 if rx else 0x80)
                timing = rnd.randrange(1 << 16) << 16 | rnd.randrange(1 << 16)
            else:                   # any value
                setup, ctrl, timing = rnd.getrandbits(31), rnd.getrandbits(32), rnd.getrandbits(32)
            out.append({"INITIAL_SETUP": U(setup, 31), "LGFLEN": N(lg), "HAS_TX": B(tx), "HAS_RX": B(rx),
                        "HAS_DE": B(de), "HAS_RE": B(re_), "HAS_FLOW": B(fl), "DEF_CTRL": U(ctrl, 32),
                        "DEF_TIMING": U(timing, 32)})
    return out


_HEX_KEYS = ("INITIAL_SETUP", "DEF_CTRL", "DEF_TIMING")


def _label(params):
    return hdlproof.format_label(params, hex_keys=_HEX_KEYS)


def _done_labels(log):
    return hdlproof.done_labels(log)


def sweep(jobs=None, log=None, resume=False):
    worker = functools.partial(check, "axiluart_phy")
    res = hdlproof.sweep(worker, sweep_sets(), label_fn=_label, jobs=jobs, log=log, resume=resume)
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    if sys.argv[1:2] == ["--sweep"]:
        # equiv.py --sweep [LOG] [--resume] [--jobs N]
        a = sys.argv[2:]
        jobs = int(a[a.index("--jobs") + 1]) if "--jobs" in a else None
        pos = [x for i, x in enumerate(a) if not x.startswith("--") and (i == 0 or a[i - 1] != "--jobs")]
        sys.exit(sweep(jobs=jobs, log=pos[0] if pos else None, resume="--resume" in a))
    sys.exit(main(sys.argv[1:] or None))
