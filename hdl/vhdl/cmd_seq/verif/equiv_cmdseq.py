#!/usr/bin/env python3
"""Prove that the 1:1 VHDL-93 translation of cmd_seq behaves like the Verilog original.

    python3 hdl/vhdl/cmd_seq/verif/equiv_cmdseq.py
    python3 hdl/vhdl/cmd_seq/verif/equiv_cmdseq.py cmd_seq_core
    python3 hdl/vhdl/cmd_seq/verif/equiv_cmdseq.py --sweep hdl/vhdl/cmd_seq/reports/sweep.log [--resume] [--jobs 2]

Thin wrapper over `scripts/hdlproof.py` (V1 equivalence + V2 parallel resumable sweep).
V1 / V2 prove the 1:1 translation in `../ref/` (synchronous reset and initial values as in the
Verilog); the reset-refactored files in `hdl/vhdl/cmd_seq/` are proven equal to `../ref/` after
reset by V3 (`hdl/vhdl/cmd_seq/verif/cmdseq_reset_v3.py`).
`cmd_seq_core` is proven directly via `hdlproof.check_v1`. `cmd_seq` and `cmd_seq_axi4`
are proven compositionally (100% unbounded) on a single Yosys elaboration per side by
cutting submodule boundaries (`u_core`, `u_cmd_seq`) into explicit cut-point ports:
every submodule instance is proven with its exact propagated generics, and every wrapper
layer is proven against the exact cut boundary including all flip-flop initial values.

Needs Yosys with the GHDL plugin (`yosys -m ghdl`). Exit code 0 = every proof passed.
"""
import copy
import json
import os
import random
import re
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
BLOCK = os.path.dirname(HERE)
REF = os.path.join(BLOCK, "ref")
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(BLOCK)))
RTL = os.path.join(ROOT, "hdl", "cmd_seq", "rtl")
SCRIPTS = os.path.join(ROOT, "scripts")
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)

import hdlproof  # noqa: E402
from hdlproof import B, N, U  # noqa: E402

FILE_LISTS = {
    "cmd_seq_core": (["cmd_seq_core.v"], ["cmd_seq_core.vhd"]),
    "cmd_seq": (["cmd_seq_core.v", "cmd_seq.v"], ["cmd_seq_core.vhd", "cmd_seq.vhd"]),
    "cmd_seq_axi4": (
        ["cmd_seq_core.v", "cmd_seq.v", "cmd_seq_axi4.v"],
        ["cmd_seq_core.vhd", "cmd_seq.vhd", "cmd_seq_axi4.vhd"],
    ),
}

_HEX_KEYS = ("SELF_ID", "SELF_HI", "FWD_BASE", "FWD_MASK")


def _verilog_files(top):
    return [os.path.join(RTL, f) for f in FILE_LISTS[top][0]]


def _vhdl_files(top, vhdl_dir=None):
    base = vhdl_dir or REF
    return [os.path.join(base, f) for f in FILE_LISTS[top][1]]


def _cut_submodule(data, top, cell_name):
    """Extract `cell_name` from `data['modules'][top]` into `(parent_mod, sub_mod, sig_map)`.

    Replaces the submodule instance with primary cut-point ports on `parent_mod`
    (`__cut_<cell_name>_<port>`) and returns the exact port signature `{lower_name: (dir, width)}`
    so gold and gate boundaries can be verified identical.
    """
    mods = data["modules"]
    parent = copy.deepcopy(mods[top])
    if cell_name not in parent["cells"]:
        raise RuntimeError(f"Submodule cell {cell_name!r} not found in {top!r}")
    cell = parent["cells"].pop(cell_name)
    sub_type = cell["type"]
    sub = copy.deepcopy(mods[sub_type])
    sig_map = {}
    for pname, pinfo in sub["ports"].items():
        pdir = pinfo["direction"]
        bits = list(cell["connections"][pname])
        cut_dir = "output" if pdir == "input" else "input"
        cut_name = f"__cut_{cell_name}_{pname.lower()}"
        parent["ports"][cut_name] = {"direction": cut_dir, "bits": bits}
        parent["netnames"][cut_name] = {"hide_name": 0, "bits": bits, "attributes": {}}
        sig_map[pname.lower()] = (pdir, len(bits))
    return parent, sub, sig_map


def _equiv_json_pair(top, gold_json, gate_json, work, tag, *, seq=5, tries=4):
    """Run Yosys `equiv_make`/`equiv_simple`/`equiv_induct` + init check on two JSON modules."""
    gj = os.path.join(work, f"{tag}_gold_p.json")
    hj = os.path.join(work, f"{tag}_gate_p.json")
    gr = os.path.join(work, f"{tag}_gold.il")
    hr = os.path.join(work, f"{tag}_gate.il")
    for src_js, out_js, out_il in ((gold_json, gj, gr), (gate_json, hj, hr)):
        ok, log = hdlproof.run_yosys(
            f"read_json {hdlproof._q(src_js)}\n"
            f"prep -top {top} -flatten\n"
            f"memory_map\n"
            f"opt_clean\n"
            f"write_json {hdlproof._q(out_js)}\n"
            f"write_rtlil {hdlproof._q(out_il)}\n",
            work, tries=tries, ghdl=False,
        )
        if not ok:
            return dict(ok=False, proven=0, unproven=-1, inits=[], log=log)

    gold_names = {n.lower(): n for n in hdlproof._names(gj, top)}
    renames = [
        (n, gold_names[n.lower()])
        for n in hdlproof._names(hj, top)
        if n.lower() in gold_names and gold_names[n.lower()] != n
    ]
    rename_cmds = "\n".join(f"rename {hdlproof._esc(a)} {hdlproof._esc(b)}" for a, b in renames)
    cd_block = f"cd gate\n{rename_cmds}\ncd ..\n" if rename_cmds else ""
    status_path = os.path.join(work, f"{tag}_status.txt")

    ok, log = hdlproof.run_yosys(
        f"read_rtlil {hdlproof._q(gr)}\nrename {top} gold\n"
        f"read_rtlil {hdlproof._q(hr)}\nrename {top} gate\n"
        f"{cd_block}"
        f"equiv_make gold gate equiv\n"
        f"hierarchy -top equiv\n"
        f"equiv_simple -seq {int(seq)}\n"
        f"equiv_induct -seq {int(seq)}\n"
        f"tee -o {hdlproof._q(status_path)} equiv_status\n",
        work, tries=tries, ghdl=False,
    )
    status = ""
    if os.path.exists(status_path):
        with open(status_path, encoding="utf-8", errors="replace") as fh:
            status = fh.read()
    m = re.search(r"Of those cells (\d+) are proven and (\d+) are unproven", status)
    proven, unproven = (int(m.group(1)), int(m.group(2))) if m else (0, -1)
    gi = hdlproof._inits(gj, top)
    hi = hdlproof._inits(hj, top)
    bad_init = [
        (n, gi[n], hi[n])
        for n in sorted(set(gi) & set(hi))
        if gi[n] is not None and gi[n] != hi[n]
    ]
    return dict(
        ok=ok and unproven == 0 and proven > 0 and not bad_init,
        proven=proven,
        unproven=unproven,
        inits=bad_init,
        log=log if not ok else status,
    )


_PF_FLOW = (
    "synth_microchip -top {top} -family polarfire -noiopad -run :map_ffs\n"
    "setattr -unset init w:*\n"
    "synth_microchip -top {top} -family polarfire -noiopad -run map_ffs:"
)


def _synth_stats_cmdseq(top, read_cmd, work, side, tries, target):
    txt = os.path.join(work, f"{side}_{target}.txt")
    if target == "polarfire":
        flow = _PF_FLOW.format(top=top)
    else:
        flow = hdlproof.SYNTH_TARGETS[target]["flow"].format(top=top)
    hdlproof.run_yosys(f"{read_cmd}\n{flow}\ntee -o {hdlproof._q(txt)} stat\n", work, tries=tries)
    if not os.path.exists(txt):
        return {}
    with open(txt, encoding="utf-8", errors="replace") as fh:
        return hdlproof._stat(fh.read(), target)


def _synth_both_cmdseq(res, top, read_gold, read_gate, work, tries):
    """Run PolarFire (clearing FF init after map_ffram) and Cyclone V synthesis."""
    for i, t in enumerate(hdlproof.DEFAULT_TARGETS):
        g = _synth_stats_cmdseq(top, read_gold, work, "gold", tries, t)
        h = _synth_stats_cmdseq(top, read_gate, work, "gate", tries, t)
        res[f"gold_{t}"], res[f"gate_{t}"] = g, h
        if i == 0:
            res["gold"], res["gate"] = g, h


def _check_compositional(top, params, *, synth=True, tries=4, vhdl_dir=None):
    """Prove `cmd_seq` or `cmd_seq_axi4` compositionally across module boundaries."""
    params = params or {}
    vfiles = _verilog_files(top)
    hfiles = _vhdl_files(top, vhdl_dir=vhdl_dir)

    with tempfile.TemporaryDirectory(prefix="cmdseq_eq_") as work:
        read_gold = hdlproof._read_verilog_cmd(top, vfiles, params)
        read_gate = hdlproof._read_vhdl_cmd(top, hfiles, params, work, "gate")

        gold_h = os.path.join(work, "gold_h.json")
        gate_h = os.path.join(work, "gate_h.json")
        for read_cmd, out_js in ((read_gold, gold_h), (read_gate, gate_h)):
            ok, log = hdlproof.run_yosys(
                f"{read_cmd}\nproc\nwrite_json {hdlproof._q(out_js)}\n",
                work, tries=tries,
            )
            if not ok:
                return dict(ok=False, proven=0, unproven=-1, inits=[], gold={}, gate={}, log=log)

        with open(gold_h, encoding="utf-8") as fh:
            g_data = json.load(fh)
        with open(gate_h, encoding="utf-8") as fh:
            h_data = json.load(fh)

        parts = []
        if top == "cmd_seq_axi4":
            g_axi4, g_seq_sub, g_sig_axi4 = _cut_submodule(g_data, "cmd_seq_axi4", "u_cmd_seq")
            h_axi4, h_seq_sub, h_sig_axi4 = _cut_submodule(h_data, "cmd_seq_axi4", "u_cmd_seq")
            if g_sig_axi4 != h_sig_axi4:
                return dict(
                    ok=False, proven=0, unproven=-1, inits=[], gold={}, gate={},
                    log=f"cmd_seq_axi4 cut boundary mismatch: gold={g_sig_axi4} gate={h_sig_axi4}",
                )
            g_core_type = g_seq_sub["cells"]["u_core"]["type"]
            h_core_type = h_seq_sub["cells"]["u_core"]["type"]
            g_seq_wrap_data = {
                "creator": g_data["creator"],
                "modules": {"cmd_seq": g_seq_sub, g_core_type: g_data["modules"][g_core_type]},
            }
            h_seq_wrap_data = {
                "creator": h_data["creator"],
                "modules": {"cmd_seq": h_seq_sub, h_core_type: h_data["modules"][h_core_type]},
            }
            g_seq, g_core, g_sig_seq = _cut_submodule(g_seq_wrap_data, "cmd_seq", "u_core")
            h_seq, h_core, h_sig_seq = _cut_submodule(h_seq_wrap_data, "cmd_seq", "u_core")
            if g_sig_seq != h_sig_seq:
                return dict(
                    ok=False, proven=0, unproven=-1, inits=[], gold={}, gate={},
                    log=f"cmd_seq cut boundary mismatch: gold={g_sig_seq} gate={h_sig_seq}",
                )
            parts.append(("cmd_seq_axi4", g_data["creator"], g_axi4, h_data["creator"], h_axi4, 5))
            parts.append(("cmd_seq", g_data["creator"], g_seq, h_data["creator"], h_seq, 2))
            parts.append(("cmd_seq_core", g_data["creator"], g_core, h_data["creator"], h_core, 5))
        elif top == "cmd_seq":
            g_seq, g_core, g_sig_seq = _cut_submodule(g_data, "cmd_seq", "u_core")
            h_seq, h_core, h_sig_seq = _cut_submodule(h_data, "cmd_seq", "u_core")
            if g_sig_seq != h_sig_seq:
                return dict(
                    ok=False, proven=0, unproven=-1, inits=[], gold={}, gate={},
                    log=f"cmd_seq cut boundary mismatch: gold={g_sig_seq} gate={h_sig_seq}",
                )
            parts.append(("cmd_seq", g_data["creator"], g_seq, h_data["creator"], h_seq, 2))
            parts.append(("cmd_seq_core", g_data["creator"], g_core, h_data["creator"], h_core, 5))
        else:
            raise ValueError(f"Unsupported compositional top: {top!r}")

        total_proven = 0
        total_unproven = 0
        all_inits = []
        logs = []
        all_ok = True
        part_results = {}

        for p_top, g_cre, g_mod, h_cre, h_mod, seq in parts:
            gp = os.path.join(work, f"{p_top}_gold.json")
            hp = os.path.join(work, f"{p_top}_gate.json")
            with open(gp, "w", encoding="utf-8") as fh:
                json.dump({"creator": g_cre, "modules": {p_top: g_mod}}, fh)
            with open(hp, "w", encoding="utf-8") as fh:
                json.dump({"creator": h_cre, "modules": {p_top: h_mod}}, fh)

            pr = _equiv_json_pair(p_top, gp, hp, work, p_top, seq=seq, tries=tries)
            part_results[p_top] = pr
            logs.append(f"=== {p_top} ===\n{pr['log']}")
            all_inits.extend((f"{p_top}.{n}", g, h) for n, g, h in pr["inits"])
            total_proven += pr["proven"]
            if pr["unproven"] < 0 or total_unproven < 0:
                total_unproven = -1
            else:
                total_unproven += pr["unproven"]
            if not pr["ok"]:
                all_ok = False

        res = dict(
            ok=all_ok,
            proven=total_proven,
            unproven=total_unproven,
            inits=all_inits,
            parts=part_results,
            gold={},
            gate={},
            log="\n".join(logs),
        )
        if synth and res["ok"]:
            _synth_both_cmdseq(res, top, read_gold, read_gate, work, tries)
        return res


def check(top, params, synth=True, tries=4, vhdl_dir=None):
    """Prove one module (`cmd_seq_core`, `cmd_seq`, or `cmd_seq_axi4`) for one parameter set."""
    if top == "cmd_seq_core":
        res = hdlproof.check_v1(
            top,
            _verilog_files(top),
            _vhdl_files(top, vhdl_dir=vhdl_dir),
            params,
            synth=False,
            tries=tries,
        )
        if synth and res["ok"]:
            with tempfile.TemporaryDirectory(prefix="cmdseq_synth_") as work:
                read_gold = hdlproof._read_verilog_cmd(top, _verilog_files(top), params)
                read_gate = hdlproof._read_vhdl_cmd(top, _vhdl_files(top, vhdl_dir=vhdl_dir), params, work, "gate")
                _synth_both_cmdseq(res, top, read_gold, read_gate, work, tries)
        return res
    return _check_compositional(top, params, synth=synth, tries=tries, vhdl_dir=vhdl_dir)


# V1 parameter sets: defaults + boundary/option combinations across all three entities.
V1_SETS = [
    ("core_defaults", "cmd_seq_core", {}),
    ("core_small_notmo", "cmd_seq_core", {
        "SELF_ID": U(0xA5, 8), "IMEM_AW": N(3), "DMEM_AW": N(2), "BUS_TIMEOUT": N(0),
    }),
    ("core_min_aw", "cmd_seq_core", {
        "SELF_ID": U(0xFF, 8), "IMEM_AW": N(1), "DMEM_AW": N(1), "BUS_TIMEOUT": N(1),
    }),
    ("core_max_aw", "cmd_seq_core", {
        "SELF_ID": U(0x10, 8), "IMEM_AW": N(16), "DMEM_AW": N(13), "BUS_TIMEOUT": N(65535),
    }),
    ("seq_defaults", "cmd_seq", {}),
    ("seq_small", "cmd_seq", {
        "IMEM_AW": N(3), "DMEM_AW": N(2), "PT_TIMEOUT": N(4), "BUS_TIMEOUT": N(4),
    }),
    ("seq_addr_check", "cmd_seq", {
        "SELF_ID": U(0x10, 8), "ADDR_CHECK": B(1), "SELF_HI": U(0x03, 8),
        "FWD_BASE": U(0x0300_0000, 32), "FWD_MASK": U(0xFF00_0000, 32),
        "IMEM_AW": N(4), "DMEM_AW": N(3), "PT_TIMEOUT": N(16), "BUS_TIMEOUT": N(16),
    }),
    ("seq_min_tmo", "cmd_seq", {
        "SELF_ID": U(0x5A, 8), "ADDR_CHECK": B(1), "SELF_HI": U(0x80, 8),
        "FWD_BASE": U(0x805A_0000, 32), "FWD_MASK": U(0xFFFF_0000, 32),
        "IMEM_AW": N(1), "DMEM_AW": N(1), "PT_TIMEOUT": N(1), "BUS_TIMEOUT": N(0),
    }),
    ("axi4_defaults", "cmd_seq_axi4", {}),
    ("axi4_ids_addr_check", "cmd_seq_axi4", {
        "SELF_ID": U(0x04, 8), "ADDR_CHECK": B(1), "SELF_HI": U(0x12, 8),
        "FWD_BASE": U(0x1204_0000, 32), "FWD_MASK": U(0xFFFC_0000, 32),
        "IMEM_AW": N(3), "DMEM_AW": N(2), "PT_TIMEOUT": N(8), "BUS_TIMEOUT": N(8),
        "S_ID_WIDTH": N(4), "M_ID_WIDTH": N(8),
    }),
]

# Quick subset run by pytest (runs under ~2 min with synthesis checks).
QUICK_NAMES = (
    "core_defaults",
    "core_small_notmo",
    "seq_small",
    "seq_addr_check",
    "seq_min_tmo",
    "axi4_ids_addr_check",
)
QUICK_SETS = [item for item in V1_SETS if item[0] in QUICK_NAMES]


# V2 sweep: 48 sets across cmd_seq_core (16), cmd_seq (24), and cmd_seq_axi4 (8).
def sweep_sets(seed=1):
    rnd = random.Random(seed)
    out = []

    core_imem = (1, 2, 3, 5, 8, 9, 10, 12, 16)
    core_dmem = (1, 2, 3, 4, 6, 8, 9, 11, 13)
    core_tmo = (0, 1, 2, 4, 16, 1024, 65535)
    core_ids = (0x00, 0x01, 0x55, 0x80, 0xA5, 0xFE, 0xFF)
    for i in range(16):
        if i == 0:
            p = {}
        else:
            p = {
                "SELF_ID": U(core_ids[i % len(core_ids)] if i < 7 else rnd.getrandbits(8), 8),
                "IMEM_AW": N(core_imem[i % len(core_imem)]),
                "DMEM_AW": N(core_dmem[(i * 2 + 1) % len(core_dmem)]),
                "BUS_TIMEOUT": N(core_tmo[i % len(core_tmo)]),
            }
        out.append(("cmd_seq_core", p))

    seq_imem = (1, 2, 3, 4, 5, 6, 7, 8, 9, 10)
    seq_dmem = (1, 2, 3, 4, 5, 6, 7, 8, 9)
    pt_tmos = (1, 2, 4, 16, 1024, 65535)
    bus_tmos = (0, 1, 4, 1024)
    masks = (0xFFFF_0000, 0xFF00_0000, 0xFFFC_0000, 0x8000_0000, 0x0000_0000)
    for i in range(24):
        if i == 0:
            p = {}
        else:
            imem_aw = seq_imem[i % len(seq_imem)]
            dmem_aw = seq_dmem[(i * 3 + 1) % len(seq_dmem)]
            addr_chk = i % 2
            sid = rnd.getrandbits(8)
            shi = 0x80 | rnd.getrandbits(7) if (i % 3 == 0) else rnd.getrandbits(8)
            if i == 23:
                # Empty subsystem: FWD_BASE=1, FWD_MASK=0 (never forwards)
                fmask, fbase = 0, 1
            else:
                fmask = masks[i % len(masks)]
                fbase = ((shi << 24) | (sid << 16)) & fmask
            p = {
                "SELF_ID": U(sid, 8),
                "ADDR_CHECK": B(addr_chk),
                "SELF_HI": U(shi, 8),
                "FWD_BASE": U(fbase, 32),
                "FWD_MASK": U(fmask, 32),
                "IMEM_AW": N(imem_aw),
                "DMEM_AW": N(dmem_aw),
                "PT_TIMEOUT": N(pt_tmos[i % len(pt_tmos)]),
                "BUS_TIMEOUT": N(bus_tmos[i % len(bus_tmos)]),
            }
        out.append(("cmd_seq", p))

    id_widths = (1, 2, 4, 8, 16)
    for i in range(8):
        if i == 0:
            p = {}
        else:
            sid = rnd.getrandbits(8)
            shi = rnd.getrandbits(8)
            fmask = 0xFF00_0000 if (i % 2) else 0xFFFF_0000
            fbase = ((shi << 24) | (sid << 16)) & fmask
            p = {
                "SELF_ID": U(sid, 8),
                "ADDR_CHECK": B(i % 2),
                "SELF_HI": U(shi, 8),
                "FWD_BASE": U(fbase, 32),
                "FWD_MASK": U(fmask, 32),
                "IMEM_AW": N(9 if i == 7 else (1 + (i % 5))),
                "DMEM_AW": N(8 if i == 7 else (1 + ((i * 2) % 4))),
                "PT_TIMEOUT": N(pt_tmos[i % len(pt_tmos)]),
                "BUS_TIMEOUT": N(bus_tmos[i % len(bus_tmos)]),
                "S_ID_WIDTH": N(id_widths[i % len(id_widths)]),
                "M_ID_WIDTH": N(id_widths[(i + 2) % len(id_widths)]),
            }
        out.append(("cmd_seq_axi4", p))

    return out


def _sweep_label(entry):
    top, params = entry
    return f"{top} | {hdlproof.format_label(params, hex_keys=_HEX_KEYS)}"


def _sweep_worker(entry, synth=True):
    top, params = entry
    # Skip Yosys FPGA gate-level synthesis on the largest RAM sweep sets to stay fast under 3 GB RAM;
    # default sizes (IMEM_AW=9, DMEM_AW=8) are synthesized and checked in V1.
    do_synth = synth and (params.get("IMEM_AW", (9,))[0] <= 7) and (params.get("DMEM_AW", (8,))[0] <= 6)
    return check(top, params, synth=do_synth)


def run_sweep(jobs=2, log=None, resume=False, synth=True):
    import functools
    worker = functools.partial(_sweep_worker, synth=synth)
    res = hdlproof.sweep(worker, sweep_sets(), label_fn=_sweep_label, jobs=jobs, log=log, resume=resume)
    return 0 if res["ok"] else 1


def main(argv=None):
    tops = set(argv) if argv else None
    if tops:
        unknown = tops - set(FILE_LISTS)
        if unknown:
            print(f"Unknown module(s): {sorted(unknown)}", file=sys.stderr)
            return 2

    failed = []
    for name, top, params in V1_SETS:
        if tops and top not in tops:
            continue
        r = check(top, params, synth=True)
        label = hdlproof.format_label(params, hex_keys=_HEX_KEYS) or "defaults"
        res_str = " ".join(
            f"{t}: LUT {r.get('gold_' + t, {}).get('LUT')}->{r.get('gate_' + t, {}).get('LUT')} "
            f"FF {r.get('gold_' + t, {}).get('FF')}->{r.get('gate_' + t, {}).get('FF')} "
            f"RAM {r.get('gold_' + t, {}).get('RAM')}->{r.get('gate_' + t, {}).get('RAM')}"
            for t in hdlproof.DEFAULT_TARGETS
        )
        init_msg = f", inits={r['inits']}" if r.get("inits") else ""
        print(
            f"{'PROVEN' if r['ok'] else 'FAILED'} {r['proven']}/{r['unproven']}{init_msg} "
            f"{res_str} | {name} ({top}: {label})",
            flush=True,
        )
        if not r["ok"]:
            failed.append(name)
            print(r["log"][-3000:], flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    args = sys.argv[1:]
    if args[:1] == ["--sweep"]:
        a = args[1:]
        jobs = int(a[a.index("--jobs") + 1]) if "--jobs" in a else 2
        no_synth = "--no-synth" in a
        resume = "--resume" in a
        pos = [x for i, x in enumerate(a) if not x.startswith("--") and (i == 0 or a[i - 1] != "--jobs")]
        sys.exit(run_sweep(jobs=jobs, log=pos[0] if pos else None, resume=resume, synth=not no_synth))
    sys.exit(main(args))
