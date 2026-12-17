#!/usr/bin/env python3
"""Prove that the 1:1 VHDL-93 translation of addrdecode behaves exactly like the Verilog original.

    python3 hdl/vhdl/interconnect/verif/equiv_addrdecode.py
    python3 hdl/vhdl/interconnect/verif/equiv_addrdecode.py --sweep hdl/vhdl/interconnect/reports/sweep_addrdecode.log [--resume] [--jobs N]

Thin wrapper over `scripts/hdlproof.py` (V1 equivalence + V2 sweep). V1 / V2 prove the 1:1
translation in `../ref/` (synchronous reset, initial values as in the Verilog); the reset-refactored
file in `hdl/vhdl/interconnect/` is proven equal to `../ref/` after reset by V3 (`tests/test_interconnect_reset.py`).
Needs Yosys with the GHDL plugin (`yosys -m ghdl`). Exit code 0 = every proof passed.
"""
import hashlib
import os
import random
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
BLOCK = os.path.dirname(HERE)
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(BLOCK)))
SCRIPTS = os.path.join(ROOT, "scripts")
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)

import hdlproof  # noqa: E402
from hdlproof import B, N, U  # noqa: E402

REF = os.path.join(BLOCK, "ref")
VERILOG = [os.path.join(ROOT, "hdl", "v2005", "interconnect", "addrdecode.v")]
VHDL = [os.path.join(REF, "addrdecode.vhd")]

MAX_SLAVE_BITS = 2048
MAX_NS = 64


def pack_vec(entries, aw):
    """Pack NS AW-bit words (slave 0 in LSBs) into a single integer."""
    mask = (1 << aw) - 1
    out = 0
    for idx, val in enumerate(entries):
        out |= (val & mask) << (idx * aw)
    return out


def addr_param(entries, aw):
    """Build SLAVE_ADDR / SLAVE_MASK generic tuple (Verilog int, 2048-bit VHDL string)."""
    return U(pack_vec(entries, aw), MAX_SLAVE_BITS)


def access_param(mask):
    """Build ACCESS_ALLOWED generic tuple (Verilog int, 64-bit VHDL string)."""
    return U(mask, MAX_NS)


# SLAVE_ADDR / SLAVE_MASK are [NS*AW-1:0] in Verilog and 2048-bit vectors in VHDL
# (VHDL-93 generics cannot depend on other generics); only the low NS*AW bits are used.
# Similarly ACCESS_ALLOWED is 64-bit in VHDL and only the low NS bits are used.
PARAMS = [
    {},
    {
        "NS": N(8),
        "AW": N(32),
        "DW": N(3),
        "OPT_REGISTERED": B(1),
        "OPT_LOWPOWER": B(0),
    },
    {
        "NS": N(4),
        "AW": N(16),
        "DW": N(8),
        "SLAVE_ADDR": addr_param([0x0000, 0x4000, 0x8000, 0xC000], 16),
        "SLAVE_MASK": addr_param([0xF000, 0xF000, 0xF000, 0xF000], 16),
        "ACCESS_ALLOWED": access_param(0b1011),
        "OPT_REGISTERED": B(1),
        "OPT_LOWPOWER": B(1),
    },
    {
        "NS": N(1),
        "AW": N(12),
        "DW": N(4),
        "SLAVE_ADDR": addr_param([0x000], 12),
        "SLAVE_MASK": addr_param([0x000], 12),
        "ACCESS_ALLOWED": access_param(0b1),
        "OPT_REGISTERED": B(0),
        "OPT_LOWPOWER": B(0),
    },
    {
        "NS": N(1),
        "AW": N(12),
        "DW": N(4),
        "SLAVE_ADDR": addr_param([0x800], 12),
        "SLAVE_MASK": addr_param([0xF00], 12),
        "ACCESS_ALLOWED": access_param(0b1),
        "OPT_REGISTERED": B(1),
        "OPT_LOWPOWER": B(1),
    },
    {
        "NS": N(4),
        "AW": N(16),
        "DW": N(16),
        "SLAVE_ADDR": addr_param([0x0000, 0x4000, 0x8000, 0xC000], 16),
        "SLAVE_MASK": addr_param([0x0000, 0xC000, 0xC000, 0xF000], 16),
        "ACCESS_ALLOWED": access_param(0xF),
        "OPT_REGISTERED": B(1),
        "OPT_LOWPOWER": B(0),
    },
    {
        "NS": N(4),
        "AW": N(16),
        "DW": N(8),
        "SLAVE_ADDR": addr_param([0x0000, 0x4000, 0x4000, 0x8000], 16),
        "SLAVE_MASK": addr_param([0x0000, 0xC000, 0xF000, 0xC000], 16),
        "ACCESS_ALLOWED": access_param(0b1110),
        "OPT_REGISTERED": B(0),
        "OPT_LOWPOWER": B(1),
    },
    {
        "NS": N(16),
        "AW": N(32),
        "DW": N(3),
        "SLAVE_ADDR": addr_param([0x03000000 + i * 0x00010000 for i in range(16)], 32),
        "SLAVE_MASK": addr_param([0xFFFF0000] * 16, 32),
        "ACCESS_ALLOWED": access_param(0xFFFE),
        "OPT_REGISTERED": B(1),
        "OPT_LOWPOWER": B(1),
    },
]

PARAM_NAMES = [
    "defaults",
    "xbar_reg_8s",
    "reg_lp_4s_partial",
    "single_default_comb",
    "single_masked_reg_lp",
    "default_slave0_reg",
    "overlap_denied0_lp",
    "wide_16s_32b_reg_lp",
]


def check(params, synth=True):
    return hdlproof.check_v1("addrdecode", VERILOG, VHDL, params, synth=synth)


SWEEP_NS = (1, 2, 3, 4, 6, 8, 12, 16)
SWEEP_AW = (8, 12, 16, 20, 24, 32)
SWEEP_DW = (1, 3, 8, 16, 32, 38)


def _make_map(ns, aw, mode, rnd):
    """Build seeded (SLAVE_ADDR, SLAVE_MASK, ACCESS_ALLOWED) covering all decode modes."""
    full_mask = (1 << aw) - 1
    top_bits = min(aw, 5)
    top_mask = (((1 << top_bits) - 1) << (aw - top_bits)) & full_mask
    addrs = []
    masks = []
    for i in range(ns):
        if mode == 0:
            # Disjoint or distinct high-bit regions with OPT_NONESEL=1
            m = top_mask
            a = ((i * (1 << (aw - top_bits))) & m)
        elif mode == 1:
            # Catch-all default slave 0 (OPT_NONESEL=0)
            if i == 0:
                a, m = 0, 0
            else:
                m = top_mask if i % 2 else ((((1 << min(aw, 4)) - 1) << (aw - min(aw, 4))) & full_mask)
                a = rnd.getrandbits(aw) & m
        elif mode == 2:
            # Slave 0 has mask=0 but ACCESS_ALLOWED[0]=0 -> OPT_NONESEL=1
            if i == 0:
                a, m = 0, 0
            else:
                m = top_mask
                a = ((i * (1 << (aw - top_bits))) & m)
        elif mode == 3:
            # Partial ACCESS_ALLOWED with mixed mask widths
            shift = max(0, aw - (3 + (i % 3)))
            m = (full_mask << shift) & full_mask
            a = rnd.getrandbits(aw) & m
        elif mode == 4:
            # Overlapping slave regions (e.g. coarse and fine windows)
            shift = max(0, aw - (2 + (i % 4)))
            m = (full_mask << shift) & full_mask
            a = (0xA5A5A5A5 & m) if (i % 2 == 0) else (rnd.getrandbits(aw) & m)
        else:
            # MSB-set masks + random aligned bases
            m = (((1 << min(aw, 6)) - 1) << (aw - min(aw, 6))) & full_mask
            a = rnd.getrandbits(aw) & m
        addrs.append(a)
        masks.append(m)

    all_ones = (1 << ns) - 1
    if mode == 0:
        acc = all_ones
    elif mode == 1:
        acc = rnd.randint(0, all_ones) | 1  # slave 0 allowed -> OPT_NONESEL=0
    elif mode == 2:
        acc = (rnd.randint(0, all_ones) & ~1) | (0 if ns == 1 else 2)
    elif mode == 3:
        acc = 0 if ns == 2 else rnd.randint(0, all_ones)
    else:
        acc = rnd.randint(1, all_ones)
    return addrs, masks, acc


def sweep_sets(seed=1):
    """V2 sweep: 48 seeded parameter sets across NS, AW, DW, options, and address maps."""
    rnd = random.Random(seed)
    out = []
    for n_idx, ns in enumerate(SWEEP_NS):
        for mode in range(6):
            idx = len(out)
            aw = SWEEP_AW[(n_idx + mode) % len(SWEEP_AW)]
            dw = SWEEP_DW[(n_idx * 5 + mode) % len(SWEEP_DW)]
            opt_reg = (idx % 2)
            opt_lp = ((idx // 2) % 2)
            addrs, masks, acc = _make_map(ns, aw, mode, rnd)
            out.append({
                "NS": N(ns),
                "AW": N(aw),
                "DW": N(dw),
                "SLAVE_ADDR": addr_param(addrs, aw),
                "SLAVE_MASK": addr_param(masks, aw),
                "ACCESS_ALLOWED": access_param(acc),
                "OPT_REGISTERED": B(opt_reg),
                "OPT_LOWPOWER": B(opt_lp),
            })
    return out


def _short_hash(val):
    return hashlib.sha256(str(val).encode("ascii")).hexdigest()[:8]


def _label(params):
    if not params:
        return "defaults"
    parts = []
    for k, v in params.items():
        if k in ("SLAVE_ADDR", "SLAVE_MASK"):
            parts.append(f"{k}=#{_short_hash(v[0])}")
        elif k == "ACCESS_ALLOWED":
            parts.append(f"{k}={v[0]:#x}")
        else:
            parts.append(f"{k}={v[0]}")
    return " ".join(parts)


def sweep(jobs=None, log=None, resume=False):
    res = hdlproof.sweep(check, sweep_sets(), label_fn=_label, jobs=jobs, log=log, resume=resume)
    return 0 if res["ok"] else 1


def main():
    bad = 0
    for name, p in zip(PARAM_NAMES, PARAMS):
        r = check(p)
        res = " ".join(
            f"{t}: LUT {r.get('gold_' + t, {}).get('LUT')}->{r.get('gate_' + t, {}).get('LUT')} "
            f"FF {r.get('gold_' + t, {}).get('FF')}->{r.get('gate_' + t, {}).get('FF')}"
            for t in hdlproof.DEFAULT_TARGETS
        )
        print(f"{'PROVEN' if r['ok'] else 'FAILED'} {r['proven']}/{r['unproven']} {res} | {name}", flush=True)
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
