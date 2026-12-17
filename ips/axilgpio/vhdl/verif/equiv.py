#!/usr/bin/env python3
"""Prove that the 1:1 VHDL-93 translation of the axilgpio IP behaves exactly like the Verilog original.

    python3 ips/axilgpio/vhdl/verif/equiv.py          # every parameter set
    python3 ips/axilgpio/vhdl/verif/equiv.py --sweep ips/axilgpio/vhdl/reports/sweep.log [--resume] [--jobs N]

Thin wrapper over `scripts/hdlproof.py` (V1 equivalence). Points at `../ref/axilgpio.vhd` (the 1:1
translation, V3 gold) and the 1:1 skid buffer `ips/uart/vhdl/ref/skidbuffer.vhd`; the
reset-refactored `axilgpio.vhd` is checked against `../ref/` by `verif/gpio_reset_v3.py`.
Needs Yosys with the GHDL plugin (`yosys -m ghdl`). Exit code 0 = every proof passed.
"""
import os
import random
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
VHDL_DIR = os.path.dirname(HERE)
IP = os.path.dirname(VHDL_DIR)
ROOT = os.path.dirname(os.path.dirname(IP))
SCRIPTS = os.path.join(ROOT, "scripts")
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)

import hdlproof  # noqa: E402
from hdlproof import B, N, U  # noqa: E402

REF = os.path.join(VHDL_DIR, "ref")
VERILOG = [os.path.join(IP, "hdl", "axilgpio.v"), os.path.join(ROOT, "hdl", "v2005", "common", "skidbuffer.v")]
VHDL = [os.path.join(ROOT, "ips", "uart", "vhdl", "ref", "skidbuffer.vhd"), os.path.join(REF, "axilgpio.vhd")]

# DEFAULT_OUTPUT is [NOUT-1:0] in Verilog and a 32-bit vector in VHDL (VHDL-93 generics cannot
# depend on other generics); only the low NOUT bits are used, so the values below fit NOUT.
PARAMS = [
    {},
    {"NOUT": N(32), "NIN": N(32), "DEFAULT_OUTPUT": U(0xA5C3_0F81, 32)},
    {"NOUT": N(8), "NIN": N(0), "DEFAULT_OUTPUT": U(0x5A, 32)},
    {"NOUT": N(1), "NIN": N(1), "DEFAULT_OUTPUT": U(1, 32), "OPT_SKIDBUFFER": B(0)},
    {"NOUT": N(12), "NIN": N(9), "OPT_LOWPOWER": B(1), "DEFAULT_OUTPUT": U(0x0F0, 32)},
    {"NOUT": N(17), "NIN": N(20), "OPT_SKIDBUFFER": B(0), "OPT_LOWPOWER": B(1),
     "C_AXI_ADDR_WIDTH": N(8), "DEFAULT_OUTPUT": U(0x1_2345, 32)},
]


# With OPT_LOWPOWER and the write skid buffer, Yosys simplifies the unused upper bits of the skid
# buffer's o_data (WDATA bits the GPIO never reads) differently on the two sides, so that internal
# net cannot be paired. It is left unpaired (hdlproof `no_match`); every output is still compared.
NO_MATCH = ["SKIDBUFFER_WRITE.axilwskid.o_data"]


def check(params, synth=True):
    return hdlproof.check_v1("axilgpio", VERILOG, VHDL, params, synth=synth, no_match=NO_MATCH)


# V2 sweep: output widths and input widths around the byte borders, every OPT_SKIDBUFFER x
# OPT_LOWPOWER pair in turn, a few address widths and a seeded random DEFAULT_OUTPUT per set.
SWEEP_NOUT = (1, 2, 7, 8, 9, 15, 16, 17, 24, 31, 32)
SWEEP_NIN = (0, 1, 5, 8, 9, 16, 31, 32)


def sweep_sets(seed=1):
    rnd = random.Random(seed)
    out = []
    for nout in SWEEP_NOUT:
        for nin in SWEEP_NIN:
            n = len(out)
            out.append({"NOUT": N(nout), "NIN": N(nin), "OPT_SKIDBUFFER": B(n % 2), "OPT_LOWPOWER": B(n // 2 % 2),
                        "C_AXI_ADDR_WIDTH": N((5, 5, 6, 12)[n % 4]),
                        "DEFAULT_OUTPUT": U(rnd.getrandbits(nout), 32)})
    return out


def _label(params):
    return hdlproof.format_label(params, hex_keys=("DEFAULT_OUTPUT",))


def sweep(jobs=None, log=None, resume=False):
    res = hdlproof.sweep(check, sweep_sets(), label_fn=_label, jobs=jobs, log=log, resume=resume)
    return 0 if res["ok"] else 1


def main():
    bad = 0
    for p in PARAMS:
        r = check(p)
        label = hdlproof.format_label(p) or "defaults"
        res = " ".join(f"{t}: LUT {r.get('gold_' + t, {}).get('LUT')}->{r.get('gate_' + t, {}).get('LUT')} "
                       f"FF {r.get('gold_' + t, {}).get('FF')}->{r.get('gate_' + t, {}).get('FF')}"
                       for t in hdlproof.DEFAULT_TARGETS)
        print(f"{'PROVEN' if r['ok'] else 'FAILED'} {r['proven']}/{r['unproven']} {res} | {label}", flush=True)
        if not r["ok"]:
            bad += 1
            print(r["log"][-3000:])
    return 1 if bad else 0


if __name__ == "__main__":
    if sys.argv[1:2] == ["--sweep"]:
        a = sys.argv[2:]
        jobs = int(a[a.index("--jobs") + 1]) if "--jobs" in a else None
        pos = [x for i, x in enumerate(a) if not x.startswith("--") and (i == 0 or a[i - 1] != "--jobs")]
        sys.exit(sweep(jobs=jobs, log=pos[0] if pos else None, resume="--resume" in a))
    sys.exit(main())
