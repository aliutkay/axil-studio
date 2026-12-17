#!/usr/bin/env python3
"""Prove that the 1:1 VHDL-93 translation of axilxbar behaves exactly like the Verilog original.

    python3 hdl/vhdl/interconnect/verif/equiv_axilxbar.py
    python3 hdl/vhdl/interconnect/verif/equiv_axilxbar.py --sweep hdl/vhdl/interconnect/reports/sweep_axilxbar.log [--resume] [--jobs N]

Thin wrapper over `scripts/hdlproof.py` (V1 equivalence + V2 sweep). V1 / V2 prove the 1:1
translations in `../ref/` (with `ips/uart/vhdl/ref/skidbuffer.vhd`, synchronous reset, initial
values as in the Verilog); the reset-refactored files in `hdl/vhdl/interconnect/` are proven equal
to `../ref/` after reset by V3 (`tests/test_interconnect_reset.py`).
Needs Yosys with the GHDL plugin (`yosys -m ghdl`). Exit code 0 = every proof passed.
"""
import argparse
import hashlib
import json
import os
import random
import signal
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
BLOCK = os.path.dirname(HERE)
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(BLOCK)))
SCRIPTS = os.path.join(ROOT, "scripts")
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)

import hdlproof  # noqa: E402
from hdlproof import B, N, U  # noqa: E402

MAX_SLAVE_BITS = 2048
DEFAULT_TIMEOUT = 600
SWEEP_TIMEOUT = 300


def skidbuffer_vhdl():
    """Return the 1:1 VHDL skidbuffer path.

    Step 1.2 moves the 1:1 VHDL skidbuffer to ips/uart/vhdl/ref/skidbuffer.vhd
    and makes hdl/vhdl/common/skidbuffer.vhd the reset-refactored version, so
    prefer ref/ when present.
    """
    ref = os.path.join(ROOT, "ips", "uart", "vhdl", "ref", "skidbuffer.vhd")
    if os.path.exists(ref):
        return ref
    return os.path.join(ROOT, "hdl", "vhdl", "common", "skidbuffer.vhd")


REF = os.path.join(BLOCK, "ref")
VERILOG = [
    os.path.join(ROOT, "hdl", "v2005", "common", "skidbuffer.v"),
    os.path.join(ROOT, "hdl", "v2005", "interconnect", "addrdecode.v"),
    os.path.join(ROOT, "hdl", "v2005", "interconnect", "axilxbar.v"),
]
VHDL = [
    skidbuffer_vhdl(),
    os.path.join(REF, "addrdecode.vhd"),
    os.path.join(REF, "axilxbar.vhd"),
]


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


# SLAVE_ADDR / SLAVE_MASK are [NS*AW-1:0] in Verilog and 2048-bit vectors in VHDL
# (VHDL-93 generics cannot depend on other generics); only the low NS*AW bits are used.
PARAMS = [
    {},
    {
        "C_AXI_DATA_WIDTH": N(8),
        "C_AXI_ADDR_WIDTH": N(8),
        "NM": N(1),
        "NS": N(1),
        "SLAVE_ADDR": addr_param([0x00], 8),
        "SLAVE_MASK": addr_param([0x00], 8),
        "OPT_LOWPOWER": B(0),
        "OPT_LINGER": N(0),
        "LGMAXBURST": N(2),
    },
    {
        "C_AXI_DATA_WIDTH": N(8),
        "C_AXI_ADDR_WIDTH": N(8),
        "NM": N(1),
        "NS": N(2),
        "SLAVE_ADDR": addr_param([0x00, 0x80], 8),
        "SLAVE_MASK": addr_param([0xC0, 0xC0], 8),
        "OPT_LOWPOWER": B(1),
        "OPT_LINGER": N(1),
        "LGMAXBURST": N(3),
    },
    {
        "C_AXI_DATA_WIDTH": N(8),
        "C_AXI_ADDR_WIDTH": N(8),
        "NM": N(2),
        "NS": N(1),
        "SLAVE_ADDR": addr_param([0x80], 8),
        "SLAVE_MASK": addr_param([0x80], 8),
        "OPT_LOWPOWER": B(1),
        "OPT_LINGER": N(2),
        "LGMAXBURST": N(3),
    },
    {
        "C_AXI_DATA_WIDTH": N(8),
        "C_AXI_ADDR_WIDTH": N(8),
        "NM": N(2),
        "NS": N(2),
        "SLAVE_ADDR": addr_param([0x00, 0x80], 8),
        "SLAVE_MASK": addr_param([0x00, 0x80], 8),
        "OPT_LOWPOWER": B(0),
        "OPT_LINGER": N(4),
        "LGMAXBURST": N(4),
    },
    {
        "C_AXI_DATA_WIDTH": N(16),
        "C_AXI_ADDR_WIDTH": N(12),
        "NM": N(2),
        "NS": N(3),
        "SLAVE_ADDR": addr_param([0x000, 0x400, 0x800], 12),
        "SLAVE_MASK": addr_param([0xC00, 0xC00, 0xC00], 12),
        "OPT_LOWPOWER": B(1),
        "OPT_LINGER": N(0),
        "LGMAXBURST": N(5),
    },
    {
        "C_AXI_DATA_WIDTH": N(8),
        "C_AXI_ADDR_WIDTH": N(8),
        "NM": N(3),
        "NS": N(2),
        "SLAVE_ADDR": addr_param([0x00, 0x80], 8),
        "SLAVE_MASK": addr_param([0xC0, 0xC0], 8),
        "OPT_LOWPOWER": B(1),
        "OPT_LINGER": N(3),
        "LGMAXBURST": N(3),
    },
    {
        "C_AXI_DATA_WIDTH": N(32),
        "C_AXI_ADDR_WIDTH": N(32),
        "NM": N(2),
        "NS": N(4),
        "SLAVE_ADDR": addr_param([0x00000000, 0x40000000, 0x80000000, 0xC0000000], 32),
        "SLAVE_MASK": addr_param([0xF0000000, 0xF0000000, 0xF0000000, 0xF0000000], 32),
        "OPT_LOWPOWER": B(1),
        "OPT_LINGER": N(4),
        "LGMAXBURST": N(5),
    },
    {
        "C_AXI_DATA_WIDTH": N(8),
        "C_AXI_ADDR_WIDTH": N(8),
        "NM": N(4),
        "NS": N(4),
        "SLAVE_ADDR": addr_param([0x00, 0x40, 0x80, 0xC0], 8),
        "SLAVE_MASK": addr_param([0xE0, 0xE0, 0xE0, 0xE0], 8),
        "OPT_LOWPOWER": B(0),
        "OPT_LINGER": N(2),
        "LGMAXBURST": N(3),
    },
]

PARAM_NAMES = [
    "defaults",
    "m1_s1_default_map",
    "m1_s2_unmapped_lp",
    "m2_s1_masked_linger",
    "m2_s2_default_s0_nolp",
    "m2_s3_unmapped_lp",
    "m3_s2_nonpow2_m",
    "m2_s4_wide_32b",
    "m4_s4_nolp",
]

# Sets taking more than ~2 minutes are skipped unless AXIL_LONG_PROOFS=1.
LONG_PARAM_NAMES = {"defaults"}


def _encode_params(params):
    return json.dumps({k: list(v) for k, v in params.items()})


def _decode_params(raw):
    return {k: tuple(v) for k, v in json.loads(raw).items()}


def _run_one_direct(params, synth=True):
    return hdlproof.check_v1("axilxbar", VERILOG, VHDL, params, synth=synth)


def check(params, synth=True, timeout=DEFAULT_TIMEOUT):
    """Run V1 equivalence for `params` in a subprocess bounded by `timeout` seconds."""
    if timeout is None:
        return _run_one_direct(params, synth=synth)
    cmd = [
        sys.executable,
        os.path.abspath(__file__),
        "--one",
        _encode_params(params),
    ]
    if not synth:
        cmd.append("--no-synth")
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
    )
    t0 = time.monotonic()
    try:
        out, err = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        if os.name == "posix":
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        else:
            proc.kill()
        proc.communicate()
        return dict(
            ok=False,
            proven=0,
            unproven=1,
            inits=[],
            gold={},
            gate={},
            log=f"TIMEOUT after {timeout}s",
            elapsed=time.monotonic() - t0,
        )
    elapsed = time.monotonic() - t0
    if proc.returncode != 0 or not out.strip():
        return dict(
            ok=False,
            proven=0,
            unproven=-1,
            inits=[],
            gold={},
            gate={},
            log=f"Subprocess failed (rc={proc.returncode}):\n{err}\n{out}",
            elapsed=elapsed,
        )
    res = json.loads(out)
    res["elapsed"] = elapsed
    return res


def _check_sweep(params):
    return check(params, synth=True, timeout=SWEEP_TIMEOUT)


def _make_map(ns, aw, mode, rnd):
    """Build seeded (SLAVE_ADDR, SLAVE_MASK) covering disjoint, default-0, and overlapping maps."""
    full_mask = (1 << aw) - 1
    top_bits = min(aw, 4)
    top_mask = (((1 << top_bits) - 1) << (aw - top_bits)) & full_mask
    addrs = []
    masks = []
    for i in range(ns):
        if mode == 0:
            # Disjoint high-bit regions with unmapped addresses
            m = top_mask
            a = (i * (1 << (aw - top_bits))) & m
        elif mode == 1:
            # Slave 0 is catch-all default (mask = 0)
            if i == 0:
                a, m = 0, 0
            else:
                m = top_mask
                a = (i * (1 << (aw - top_bits))) & m
        else:
            # MSB-set / overlapping masks
            shift = max(0, aw - (2 + (i % 3)))
            m = (full_mask << shift) & full_mask
            a = rnd.getrandbits(aw) & m
        addrs.append(a)
        masks.append(m)
    return addrs, masks


def sweep_sets(seed=1):
    """V2 sweep: 36 seeded small parameter sets across NM=1..4 x NS=1..4."""
    rnd = random.Random(seed)
    out = []
    pairs = []
    for nm in (1, 2):
        for ns in (1, 2, 3, 4):
            for _ in range(3):
                pairs.append((nm, ns))
    for ns in (1, 2, 3, 4):
        pairs.append((3, ns))
        pairs.append((3, ns))
    for ns in (1, 2, 3, 4):
        pairs.append((4, ns))

    aws = (8, 12, 16)
    lingers = (0, 1, 2, 4, 8)
    bursts = (2, 3, 4, 5)
    for idx, (nm, ns) in enumerate(pairs):
        aw = aws[idx % len(aws)]
        if nm * ns <= 4 and idx % 5 == 0:
            dw = 32
        elif idx % 2 == 0:
            dw = 8
        else:
            dw = 16
        opt_lp = idx % 2
        linger = lingers[(idx * 3) % len(lingers)]
        lgmaxburst = bursts[(idx + nm + ns) % len(bursts)]
        mode = (idx + ns) % 3
        addrs, masks = _make_map(ns, aw, mode, rnd)
        out.append({
            "C_AXI_DATA_WIDTH": N(dw),
            "C_AXI_ADDR_WIDTH": N(aw),
            "NM": N(nm),
            "NS": N(ns),
            "SLAVE_ADDR": addr_param(addrs, aw),
            "SLAVE_MASK": addr_param(masks, aw),
            "OPT_LOWPOWER": B(opt_lp),
            "OPT_LINGER": N(linger),
            "LGMAXBURST": N(lgmaxburst),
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
        else:
            parts.append(f"{k}={v[0]}")
    return " ".join(parts)


def sweep(jobs=None, log=None, resume=False):
    workers = 1 if jobs is None else min(jobs, 2)
    res = hdlproof.sweep(_check_sweep, sweep_sets(), label_fn=_label, jobs=workers, log=log, resume=resume)
    return 0 if res["ok"] else 1


def main():
    bad = 0
    for name, p in zip(PARAM_NAMES, PARAMS):
        r = check(p)
        res = " ".join(
            f"{t}: LUT {r.get('gold_' + t, {}).get('LUT')}->{r.get('gate_' + t, {}).get('LUT')} "
            f"FF {r.get('gold_' + t, {}).get('FF')}->{r.get('gate_' + t, {}).get('FF')} "
            f"CARRY {r.get('gold_' + t, {}).get('CARRY')}->{r.get('gate_' + t, {}).get('CARRY')} "
            f"RAM {r.get('gold_' + t, {}).get('RAM')}->{r.get('gate_' + t, {}).get('RAM')}"
            for t in hdlproof.DEFAULT_TARGETS
        )
        print(
            f"{'PROVEN' if r['ok'] else 'FAILED'} {r['proven']}/{r['unproven']} "
            f"({r.get('elapsed', 0.0):.1f}s) {res} | {name}",
            flush=True,
        )
        if not r["ok"]:
            bad += 1
            print(r["log"][-3000:], flush=True)
    return 1 if bad else 0


if __name__ == "__main__":
    if sys.argv[1:2] == ["--one"]:
        ap = argparse.ArgumentParser()
        ap.add_argument("--one", required=True)
        ap.add_argument("--no-synth", action="store_true")
        ns = ap.parse_args()
        res = _run_one_direct(_decode_params(ns.one), synth=not ns.no_synth)
        print(json.dumps(res))
        sys.exit(0)
    if sys.argv[1:2] == ["--sweep"]:
        a = sys.argv[2:]
        jobs = int(a[a.index("--jobs") + 1]) if "--jobs" in a else None
        pos = [x for i, x in enumerate(a) if not x.startswith("--") and (i == 0 or a[i - 1] != "--jobs")]
        sys.exit(sweep(jobs=jobs, log=pos[0] if pos else None, resume="--resume" in a))
    sys.exit(main())
