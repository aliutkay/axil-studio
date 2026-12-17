#!/usr/bin/env python3
"""Shared formal equivalence and parameter-sweep tool (roadmap step 0.3).

Supports three verification flows using Yosys with the GHDL plugin (`yosys -m ghdl`):
- V1: 1:1 equivalence between Verilog gold and VHDL gate (either `equiv_make`/`equiv_induct`
      with initial-value comparison, or `miter -equiv` + `sat -verify -tempinduct`).
- V2: Parallel, resumable parameter sweep with crash retry (one-at-a-time) and `sweep.log` output.
- V3: Reset-change miter between 1:1 VHDL gold (synchronous reset + initial values) and
      reset-refactored VHDL gate (asynchronous reset, no initial values, arbitrary start state).
"""

import argparse
import functools
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from multiprocessing import Pool


# Parameter value helpers: (Verilog value, VHDL generic string).
def B(x):
    """Boolean generic value."""
    return (int(bool(x)), "true" if x else "false")


def U(x, w):
    """std_logic_vector generic value of bit width w."""
    return (x, format(x, f"0{w}b"))


def N(x):
    """Integer / natural / positive generic value."""
    return (x, str(x))


def _as_list(paths):
    if isinstance(paths, (str, os.PathLike)):
        return [os.fspath(paths)]
    return [os.fspath(p) for p in paths]


def _q(path):
    """Quote a file path for Yosys built-in commands (paths may contain spaces)."""
    s = os.fspath(path).replace("\\", "/").replace('"', '\\"')
    return f'"{s}"'


def _ghdl_files(files, work, tag):
    """Return file arguments safe for the Yosys `ghdl` plugin.

    The Yosys GHDL plugin passes arguments directly to GHDL without stripping double quotes,
    so paths containing whitespace or quotes are staged into a space-free subdirectory inside
    `work` and referenced by relative path.
    """
    out = []
    stage = None
    for idx, raw in enumerate(_as_list(files)):
        p = os.fspath(raw).replace("\\", "/")
        if any(c.isspace() or c == '"' for c in p):
            if stage is None:
                stage = os.path.join(work, f"src_{tag}")
                os.makedirs(stage, exist_ok=True)
            safe = re.sub(r'[\s"]+', "_", os.path.basename(p))
            rel = f"src_{tag}/{idx:02d}_{safe}"
            dst = os.path.join(work, rel)
            if not os.path.exists(dst):
                try:
                    os.symlink(os.path.abspath(raw), dst)
                except OSError:
                    shutil.copy2(raw, dst)
            out.append(rel)
        else:
            out.append(p)
    return out


def have_ghdl_plugin():
    """Return True if `yosys -m ghdl` is available on PATH."""
    if not shutil.which("yosys"):
        return False
    r = subprocess.run(["yosys", "-m", "ghdl", "-q", "-p", "help ghdl"], capture_output=True, text=True)
    return r.returncode == 0


def run_yosys(script, work, tries=4, ghdl=True):
    """Run a Yosys script inside `work`, retrying transient GHDL internal errors."""
    script_path = os.path.join(work, "run.ys")
    log_path = os.path.join(work, "log.txt")
    with open(script_path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(script)
    cmd = ["yosys"] + (["-m", "ghdl"] if ghdl else []) + ["-q", "-l", log_path, "-s", script_path]
    r = None
    log = ""
    for _ in range(tries):
        r = subprocess.run(cmd, capture_output=True, text=True, cwd=work)
        txt = ""
        if os.path.exists(log_path):
            with open(log_path, encoding="utf-8", errors="replace") as fh:
                txt = fh.read()
        log = txt + r.stderr
        if r.returncode == 0 or "GHDL Bug occurred" not in log:
            break
    return (r is not None and r.returncode == 0), log


def _generics(params):
    return " ".join(f"-g{k}={v[1]}" for k, v in (params or {}).items())


def _chparams(top, params):
    if not params:
        return ""
    opts = " ".join(f"-set {k} {v[0]}" for k, v in params.items())
    return f"chparam {opts} {top}"


def _read_verilog_cmd(top, files, params):
    quoted = " ".join(_q(f) for f in _as_list(files))
    parts = [f"read_verilog -D SYNTHESIS {quoted}"]
    cp = _chparams(top, params)
    if cp:
        parts.append(cp)
    parts.append(f"hierarchy -top {top}")
    parts.append(f"rename -top {top}")
    return "\n".join(parts)


def _read_vhdl_cmd(top, files, params, work, tag):
    gfiles = " ".join(_ghdl_files(files, work, tag))
    gen = _generics(params)
    gen_part = f"{gen} " if gen else ""
    return f"ghdl --std=93c {gen_part}{gfiles} -e {top}"


def _inits(path, top):
    with open(path, encoding="utf-8") as fh:
        m = json.load(fh)["modules"][top]
    q = set()
    for c in m["cells"].values():
        if "dff" in c["type"] or "dlatch" in c["type"]:
            q.update(b for b in c["connections"].get("Q", []) if isinstance(b, int))
    bit_init = {}
    for v in m["netnames"].values():
        init = v["attributes"].get("init")
        if init:
            init = init if isinstance(init, str) else format(init, f"0{len(v['bits'])}b")
            for b, x in zip(reversed(v["bits"]), init):
                if isinstance(b, int) and x in "01":
                    bit_init[b] = x
    out = {}
    for n, v in m["netnames"].items():
        if not n.startswith("$") and v["bits"] and all(b in q for b in v["bits"]):
            bits = [bit_init.get(b) for b in reversed(v["bits"])]
            out[n.lower()] = None if any(x is None for x in bits) else "".join(bits)
    return out


# Resource counts use the project's target families (Microchip and Intel), never Xilinx:
# PolarFire through Yosys `synth_microchip` (primary) and Cyclone V through `synth_intel_alm`.
# They are proxies for comparing two descriptions of the same hardware; the final numbers come
# from Libero / Quartus (roadmap V8). PolarFire flip-flops have no power-up value, so initial
# values are dropped before `synth_microchip` (it refuses initialised flip-flops).
SYNTH_TARGETS = {
    "polarfire": dict(
        flow="proc\nsetattr -unset init w:*\nsynth_microchip -top {top} -family polarfire -noiopad",
        LUT=r"CFG\d", FF=r"SLE", CARRY=r"ARI1", RAM=r"RAM\w+|uSRAM\w*|LSRAM\w*"),
    "cyclonev": dict(
        flow="synth_intel_alm -top {top} -family cyclonev -noiopad",
        LUT=r"MISTRAL_ALUT\d|MISTRAL_NOT", FF=r"MISTRAL_FF", CARRY=r"MISTRAL_ALUT_ARITH",
        RAM=r"MISTRAL_MLAB|MISTRAL_M10K|MISTRAL_M20K"),
}
DEFAULT_TARGETS = ("polarfire", "cyclonev")
# Summary keys that must be equal between two descriptions of the same hardware
STRUCT_KEYS = ("FF", "CARRY", "RAM")


def _stat(log, target="polarfire"):
    """Cell counts from a Yosys `stat` log (both the old NAME COUNT and the 0.72 COUNT NAME
    layout) plus the summary keys LUT / FF / CARRY / RAM of `target`."""
    cells = {}
    for name, count in re.findall(r"^\s+([A-Za-z]\w*)\s+(\d+)\s*$", log, re.M):
        cells[name] = cells.get(name, 0) + int(count)
    for count, name in re.findall(r"^\s+(\d+)\s+([A-Za-z]\w*)\s*$", log, re.M):
        cells[name] = cells.get(name, 0) + int(count)
    cells = {k: v for k, v in cells.items() if k[0].isupper()}  # cell types, not statistics labels
    spec = SYNTH_TARGETS[target]
    for key in ("LUT", "FF", "CARRY", "RAM"):
        cells[key] = sum(v for k, v in list(cells.items())
                         if k not in ("LUT", "FF", "CARRY", "RAM") and re.fullmatch(spec[key], k))
    return cells


def _names(path, top):
    with open(path, encoding="utf-8") as fh:
        return [n for n in json.load(fh)["modules"][top]["netnames"] if not n.startswith("$")]


def _ports(path, mod_name):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)["modules"][mod_name]["ports"]


def _esc(name):
    return "\\" + name if not name.startswith("\\") else name


def _array_aliases(gj, hj, top):
    """Create per-element alias wires on gate for unpacked Verilog / packed VHDL arrays.

    Yosys flattens Verilog unpacked arrays (`wgrant[0]`, ...) into individual wires while GHDL
    flattens VHDL `array (0 to N-1) of std_logic_vector(W-1 downto 0)` into one packed wire
    with element 0 in the MSBs. Read-only aliases let `equiv_make` pair those internal nets.
    """
    with open(gj, encoding="utf-8") as fh:
        gm = json.load(fh)["modules"][top]["netnames"]
    with open(hj, encoding="utf-8") as fh:
        hm = json.load(fh)["modules"][top]["netnames"]

    groups = {}
    for name, info in gm.items():
        if name.startswith("$"):
            continue
        m = re.fullmatch(r"(.+)\[(\d+)\]", name)
        if m:
            groups.setdefault(m.group(1).lower(), []).append((int(m.group(2)), name, len(info["bits"])))

    hm_low = {n.lower(): (n, len(info["bits"])) for n, info in hm.items() if not n.startswith("$")}
    cmds = []
    for base_low, elems in sorted(groups.items()):
        if base_low not in hm_low:
            continue
        hname, hwidth = hm_low[base_low]
        elems.sort()
        w = elems[0][2]
        if w <= 0 or any(ew != w for _, _, ew in elems):
            continue
        if any(gname.lower() in hm_low for _, gname, _ in elems):
            continue
        n_total = elems[-1][0] + 1
        if hwidth != n_total * w:
            continue
        for idx, gname, ew in elems:
            lo = (n_total - 1 - idx) * w
            hi = lo + ew - 1
            cmds.append(f"add -wire {_esc(gname)} {ew}")
            cmds.append(f"connect -set {_esc(gname)} {_esc(hname)}[{hi}:{lo}]")
    return "\n".join(cmds)


def _synth_stats(top, read_cmd, work, side, tries=4, target="polarfire"):
    txt = os.path.join(work, f"{side}_{target}.txt")
    flow = SYNTH_TARGETS[target]["flow"].format(top=top)
    run_yosys(f"{read_cmd}\n{flow}\ntee -o {_q(txt)} stat\n", work, tries=tries)
    if not os.path.exists(txt):
        return {}
    with open(txt, encoding="utf-8", errors="replace") as fh:
        return _stat(fh.read(), target)


def _synth_both(res, top, read_gold, read_gate, work, tries, targets=DEFAULT_TARGETS):
    """Fill res["gold"] / res["gate"] (first target) and res["gold_<t>"] / res["gate_<t>"]."""
    for i, t in enumerate(targets):
        g = _synth_stats(top, read_gold, work, "gold", tries=tries, target=t)
        h = _synth_stats(top, read_gate, work, "gate", tries=tries, target=t)
        res[f"gold_{t}"], res[f"gate_{t}"] = g, h
        if i == 0:
            res["gold"], res["gate"] = g, h


def _port_renames(gold_ports, gate_ports):
    gold_lower = {n.lower(): n for n in gold_ports}
    pairs = [(n, gold_lower[n.lower()]) for n in gate_ports
             if n.lower() in gold_lower and gold_lower[n.lower()] != n]
    return "\n".join(f"rename {_esc(a)} {_esc(b)}" for a, b in pairs)


def check_v1(
    top,
    gold_verilog,
    gate_vhdl,
    params=None,
    *,
    synth=True,
    tries=4,
    method="equiv",
    reset=None,
    reset_active=0,
    seq=1,
    maxsteps=None,
    timeout=None,
    no_match=(),
):
    """V1: Prove 1:1 equivalence between Verilog gold and VHDL gate.

    `method="equiv"` uses `equiv_make` / `equiv_simple` / `equiv_induct` plus flip-flop initial
    value comparison (exact UART equivalence flow).
    `method="miter"` uses `prep -flatten; async2sync`, `miter -equiv -flatten -make_assert`, and
    `sat -verify -tempinduct -prove-asserts -set-init-undef` with optional reset asserted on step 1.

    `no_match` (equiv method only): internal net names (gold spelling) that `equiv_make` must not
    pair up (`equiv_make -blacklist`). Use it for nets that drive nothing and that Yosys simplifies
    differently on the two sides, so they cannot be proven. Leaving a pair out only removes a cut
    point: it can make a proof harder but never lets a different design pass, and every output is
    still compared.
    """
    params = params or {}
    if method not in ("equiv", "miter"):
        raise ValueError(f"Unsupported V1 method: {method!r}")
    if reset_active not in (0, 1):
        raise ValueError(f"reset_active must be 0 or 1, got {reset_active!r}")

    with tempfile.TemporaryDirectory(prefix="hdlproof_v1_") as work:
        gj = os.path.join(work, "gold.json")
        hj = os.path.join(work, "gate.json")
        gr = os.path.join(work, "gold.il")
        hr = os.path.join(work, "gate.il")
        read_gold = _read_verilog_cmd(top, gold_verilog, params)
        read_gate = _read_vhdl_cmd(top, gate_vhdl, params, work, "gate")

        if method == "equiv":
            for read, js, il in ((read_gold, gj, gr), (read_gate, hj, hr)):
                ok, log = run_yosys(
                    f"{read}\nprep -top {top} -flatten\nmemory_map\nopt_clean\n"
                    f"write_json {_q(js)}\nwrite_rtlil {_q(il)}\n",
                    work, tries=tries,
                )
                if not ok:
                    return dict(ok=False, proven=0, unproven=-1, inits=[], gold={}, gate={}, log=log)

            aliases = _array_aliases(gj, hj, top)
            gold_names = {n.lower(): n for n in _names(gj, top)}
            renames = [(n, gold_names[n.lower()]) for n in _names(hj, top)
                       if n.lower() in gold_names and gold_names[n.lower()] != n]
            rename = "\n".join(f"rename {_esc(a)} {_esc(b)}" for a, b in renames)
            alias_block = f"{aliases}\n" if aliases else ""
            rename_block = f"{rename}\n" if rename else ""
            status_path = os.path.join(work, "status.txt")
            blacklist = ""
            if no_match:
                bl_path = os.path.join(work, "no_match.txt")
                with open(bl_path, "w", encoding="utf-8", newline="\n") as fh:
                    fh.write("".join(f"{n}\n" for n in no_match))
                # equiv_make does not strip quotes: pass the name relative to `work` (the cwd)
                blacklist = "-blacklist no_match.txt "
            ok, log = run_yosys(
                f"read_rtlil {_q(gr)}\nrename {top} gold\n"
                f"read_rtlil {_q(hr)}\nrename {top} gate\n"
                f"cd gate\n{alias_block}{rename_block}cd ..\n"
                f"equiv_make {blacklist}gold gate equiv\nhierarchy -top equiv\n"
                f"equiv_simple -seq 5\nequiv_induct -seq 5\n"
                f"tee -o {_q(status_path)} equiv_status\n",
                work, tries=tries, ghdl=False,
            )
            status = ""
            if os.path.exists(status_path):
                with open(status_path, encoding="utf-8", errors="replace") as fh:
                    status = fh.read()
            m = re.search(r"Of those cells (\d+) are proven and (\d+) are unproven", status)
            proven, unproven = (int(m.group(1)), int(m.group(2))) if m else (0, -1)
            gi, hi = _inits(gj, top), _inits(hj, top)
            bad_init = [(n, gi[n], hi[n]) for n in sorted(set(gi) & set(hi))
                        if gi[n] is not None and gi[n] != hi[n]]
            res = dict(
                ok=ok and unproven == 0 and proven > 0 and not bad_init,
                proven=proven,
                unproven=unproven,
                inits=bad_init,
                gold={},
                gate={},
                log=log if not ok else status,
            )
        else:
            for side, read, js, il in (("gold", read_gold, gj, gr), ("gate", read_gate, hj, hr)):
                ok, log = run_yosys(
                    f"{read}\nprep -top {top} -flatten\nmemory_map\nasync2sync\nopt_clean\n"
                    f"rename -top {side}\nwrite_json {_q(js)}\nwrite_rtlil {_q(il)}\n",
                    work, tries=tries,
                )
                if not ok:
                    return dict(ok=False, proven=0, unproven=-1, inits=[], gold={}, gate={}, log=log)

            gold_ports = _ports(gj, "gold")
            gate_ports = _ports(hj, "gate")
            rename = _port_renames(gold_ports, gate_ports)
            rst_opt = ""
            if reset is not None:
                match = [p for p, info in gold_ports.items()
                         if p.lower() == reset.lower() and info["direction"] == "input"]
                if not match:
                    return dict(ok=False, proven=0, unproven=-1, inits=[], gold={}, gate={},
                                log=f"Reset input port {reset!r} not found on gold module {top!r}")
                rst_opt = f"-set-at 1 in_{match[0]} {reset_active} "

            extra = []
            if maxsteps is not None:
                extra.append(f"-maxsteps {int(maxsteps)}")
            if timeout is not None:
                extra.append(f"-timeout {int(timeout)}")
            extra_str = (" " + " ".join(extra)) if extra else ""
            cd_block = f"cd gate\n{rename}\ncd ..\n" if rename else ""
            ok, log = run_yosys(
                f"read_rtlil {_q(gr)}\nread_rtlil {_q(hr)}\n"
                f"{cd_block}"
                f"miter -equiv -flatten -make_assert gold gate miter\n"
                f"hierarchy -top miter\n"
                f"sat -verify -tempinduct -prove-asserts -set-init-undef -set-def-inputs "
                f"{rst_opt}-seq {int(seq)}{extra_str} miter\n",
                work, tries=tries, ghdl=False,
            )
            sat_ok = ok and "Induction step proven: SUCCESS!" in log
            if sat_ok:
                proven, unproven = 1, 0
            elif "FAIL!" in log or "Called with -verify and proof did fail" in log:
                proven, unproven = 0, 1
            else:
                proven, unproven = 0, -1
            res = dict(ok=sat_ok, proven=proven, unproven=unproven, inits=[], gold={}, gate={}, log=log)

        if synth and res["ok"]:
            _synth_both(res, top, read_gold, read_gate, work, tries)
        return res


def _build_v3_wrapper(ports, clk_port, rst_port, reset_active, qualify=None):
    """Build Verilog wrapper around `miter_core` enforcing post-reset comparison rules."""
    in_ports = [(name, len(info["bits"])) for name, info in ports.items() if info["direction"] == "input"]
    out_ports = [(name, len(info["bits"])) for name, info in ports.items() if info["direction"] == "output"]
    ports_lower = {name.lower(): name for name, _ in out_ports}
    ports_width = {name.lower(): width for name, width in out_ports}
    decls = []
    conns = []
    wires = []
    for name, width in in_ports:
        wspec = f"[{width - 1}:0] " if width > 1 else ""
        decls.append(f"  input {wspec}in_{name}")
        conns.append(f"    .in_{name}(in_{name})")

    if qualify:
        qual = {k.lower(): v.lower() for k, v in qualify.items()}
        qual_sigs = []
        seen_q = set()
        for v in qual.values():
            qname = ports_lower[v]
            if qname not in seen_q:
                seen_q.add(qname)
                qual_sigs.append((qname, ports_width[v]))
        terms = []
        for name, width in out_ports:
            if name.lower() in qual:
                q_low = qual[name.lower()]
                qname = ports_lower[q_low]
                qw = ports_width[q_low]
                if qw == 1:
                    wires.append(f"  wire cmp_{name};")
                    conns.append(f"    .cmp_{name}(cmp_{name})")
                    terms.append(f"(~cmp_{name} & gold_{qname})")
                else:
                    lane_w = width // qw
                    wspec = f"[{width - 1}:0] " if width > 1 else ""
                    wires.append(f"  wire {wspec}gold_{name};")
                    wires.append(f"  wire {wspec}gate_{name};")
                    conns.append(f"    .gold_{name}(gold_{name})")
                    conns.append(f"    .gate_{name}(gate_{name})")
                    for lane in range(qw):
                        lo = lane * lane_w
                        hi = lo + lane_w - 1
                        sel = f"[{hi}:{lo}]" if lane_w > 1 else f"[{lo}]"
                        terms.append(f"((gold_{name}{sel} != gate_{name}{sel}) & gold_{qname}[{lane}])")
            else:
                wires.append(f"  wire cmp_{name};")
                conns.append(f"    .cmp_{name}(cmp_{name})")
                terms.append(f"(~cmp_{name})")
        for qname, qw in qual_sigs:
            wspec_q = f"[{qw - 1}:0] " if qw > 1 else ""
            wires.append(f"  wire {wspec_q}gold_{qname};")
            conns.append(f"    .gold_{qname}(gold_{qname})")
        trig_expr = " | ".join(terms) if terms else "1'b0"
        wires.append(f"  wire trigger = {trig_expr};")
    else:
        wires.append("  wire trigger;")
        conns.append("    .trigger(trigger)")

    rst_released = f"in_{rst_port}" if reset_active == 0 else f"~in_{rst_port}"
    return (
        "module v3_top(\n"
        + ",\n".join(decls)
        + "\n);\n"
        + "\n".join(wires) + "\n"
        + "  miter_core u_miter (\n"
        + ",\n".join(conns)
        + "\n  );\n"
        + f"  wire rst_released = {rst_released};\n"
        + "  reg prev_rst_released = 1'b0;\n"
        + f"  always @(posedge in_{clk_port})\n"
        + "    prev_rst_released <= rst_released;\n"
        + _V3_MIN_PULSE.format(clk=clk_port)
        + "  wire cmp_en = rst_released & prev_rst_released;\n"
        + "  always @* begin\n"
        + "    if (cmp_en)\n"
        + "      assert (!trigger);\n"
        + "  end\n"
        + "endmodule\n"
    )


# A hard reset reaches an IP through a reset bridge of at least two flip-flops (RESET_STANDARD
# RST-03), so every reset pulse the IP sees lasts two clocks or more. V3 assumes exactly that: a
# reset that re-asserts later in the trace is held for at least two clocks, never one.
# Optional extra input of an adjusted gold (test code only, never the 1:1 file): driven with the
# gate's hard reset alone, so a gold adjustment can model "a register that the original only
# initialises gets that value as its asynchronous reset value" in a module that also has a soft
# reset the register must not see.
V3_GOLD_HARD_RESET = "v3_hard_reset"

_V3_MIN_PULSE = (
    "  reg prev2_rst_released = 1'b0;\n"
    "  always @(posedge in_{clk})\n"
    "    prev2_rst_released <= prev_rst_released;\n"
    "  always @* assume (!(rst_released & ~prev_rst_released & prev2_rst_released));\n"
)


def _build_v3_split_wrapper(gold_ports, gate_ports, clk_port, gate_rst, gold_rst, qualify=None,
                            gate_soft=None, undef_equal=False):
    """Wrapper for a gate with an extra asynchronous active-low reset input `gate_rst`.

    The gold has only its synchronous active-high reset `gold_rst`. In the gate the soft reset
    is the input `gate_soft` (the same port renamed, or `gold_rst` itself), or there is none
    (`gate_soft` None). The gold sees `gate_soft | ~gate_rst` (or `~gate_rst`), so both start
    and stop resetting together. Outputs are compared on every clock where `gate_rst` was high
    on the current and the previous clock.
    """
    gp = {n.lower(): (n, info) for n, info in gold_ports.items()}
    hp = {n.lower(): (n, info) for n, info in gate_ports.items()}
    rst = gate_rst.lower()
    soft = gate_soft.lower() if gate_soft else None
    decls, gconn, hconn, outs = [], [], [], []
    for key, (name, info) in hp.items():
        w = len(info["bits"])
        wspec = f"[{w - 1}:0] " if w > 1 else ""
        if info["direction"] == "input":
            decls.append(f"  input {wspec}in_{key}")
            hconn.append(f"    .{name}(in_{key})")
            if key == soft:
                gconn.append(f"    .{gp[gold_rst.lower()][0]}(in_{key} | ~in_{rst})")
            elif key in gp:
                gconn.append(f"    .{gp[key][0]}(in_{key})")
        else:
            outs.append((key, wspec))
            hconn.append(f"    .{name}(h_{key})")
            gconn.append(f"    .{gp[key][0]}(g_{key})")
    if soft is None:
        gconn.append(f"    .{gp[gold_rst.lower()][0]}(~in_{rst})")
    if V3_GOLD_HARD_RESET in gp:
        gconn.append(f"    .{gp[V3_GOLD_HARD_RESET][0]}(~in_{rst})")
    wires = "".join(f"  wire {ws}g_{k};\n  wire {ws}h_{k};\n" for k, ws in outs)
    qual = {k.lower(): v.lower() for k, v in (qualify or {}).items()}
    # `!=` (default) also fails on a bit that is undefined on either side: the strict check.
    # `undef_equal` uses `!==`: a bit undefined in both designs (an unreset datapath register the
    # 1:1 code does not reset or initialise either) is not a difference; undefined against defined
    # still is. It makes induction much harder, so it is meant for bounded proofs.
    ne = "!==" if undef_equal else "!="
    differ = " | ".join(f"((g_{k} {ne} h_{k}) & g_{qual[k]})" if k in qual else f"(g_{k} {ne} h_{k})"
                        for k, _ in outs) or "1'b0"
    return (
        "module v3_top(\n" + ",\n".join(decls) + "\n);\n" + wires
        + "  gold u_gold (\n" + ",\n".join(gconn) + "\n  );\n"
        + "  gate u_gate (\n" + ",\n".join(hconn) + "\n  );\n"
        + f"  wire rst_released = in_{gate_rst.lower()};\n"
        + "  reg prev_rst_released = 1'b0;\n"
        + f"  always @(posedge in_{clk_port.lower()})\n"
        + "    prev_rst_released <= rst_released;\n"
        + _V3_MIN_PULSE.format(clk=clk_port.lower())
        + "  wire cmp_en = rst_released & prev_rst_released;\n"
        + "  always @* begin\n"
        + f"    if (cmp_en)\n      assert (!({differ}));\n"
        + "  end\n"
        + "endmodule\n"
    )


def check_v3(
    top,
    gold_vhdl,
    gate_vhdl,
    params=None,
    *,
    clk="clk",
    reset="rst_n",
    reset_active=0,
    reset_clocks=2,
    synth=False,
    tries=4,
    maxsteps=None,
    timeout=None,
    gold_reset=None,
    qualify=None,
    gate_soft_reset="",
    baseonly=False,
    initial_reset_only=False,
    undef_equal=False,
):
    """V3: Prove reset-refactor equivalence between 1:1 VHDL gold and async-reset VHDL gate.

    Gold keeps its synchronous reset and initial values; gate strips initial values so it
    starts from an arbitrary/undef state. Reset is held active for `reset_clocks` (>= 2) at
    the beginning and may re-assert at any time later in both designs. Outputs are compared
    on every clock where reset is released at both the current and the previous clock.

    `gold_reset` (sub-modules): the gate has an extra asynchronous active-low reset input
    `reset` that the gold lacks, and keeps the gold's synchronous active-high reset input
    `gold_reset` as a soft reset. The gold's `gold_reset` is driven with `gold_reset | ~reset`;
    every other port must match. `reset_active` is then always 0.
    `gate_soft_reset`: the gate's name for that soft reset when it was renamed, or None when the
    gate has no soft reset (the gold's `gold_reset` is then driven with `~reset` only). The
    default "" means the gate keeps the gold's name.

    `qualify`: {data_output: valid_output}. The data output is compared only while the gold's
    1-bit valid output is high (data from unreset datapath registers means nothing while not
    valid); the valid output itself is always compared.
    `baseonly`: when True, run bounded base-case verification up to `maxsteps` instead of full
    temporal induction (`-tempinduct-baseonly`). Requires `maxsteps`.
    `initial_reset_only`: when True, hold hard reset released after the initial `reset_clocks`
    pulse across the `maxsteps` window (soft resets remain unconstrained). Requires `maxsteps`.
    `undef_equal` (sub-modules): a data bit undefined in both designs is not a difference (see
    `_build_v3_split_wrapper`); for bounded proofs.

    A hard reset that re-asserts later lasts at least two clocks (assumed, RST-03 bridge).
    """
    params = params or {}
    if reset_clocks < 2:
        raise ValueError(f"reset_clocks must be >= 2 for V3, got {reset_clocks!r}")
    if reset_active not in (0, 1):
        raise ValueError(f"reset_active must be 0 or 1, got {reset_active!r}")
    if baseonly and maxsteps is None:
        raise ValueError("baseonly=True requires maxsteps")
    if initial_reset_only and maxsteps is None:
        raise ValueError("initial_reset_only=True requires maxsteps")
    sat_mode = "-tempinduct-baseonly" if baseonly else "-tempinduct"

    with tempfile.TemporaryDirectory(prefix="hdlproof_v3_") as work:
        gj = os.path.join(work, "gold.json")
        hj = os.path.join(work, "gate.json")
        gr = os.path.join(work, "gold.il")
        hr = os.path.join(work, "gate.il")
        read_gold = _read_vhdl_cmd(top, gold_vhdl, params, work, "gold")
        read_gate = _read_vhdl_cmd(top, gate_vhdl, params, work, "gate")

        ok, log = run_yosys(
            f"{read_gold}\nprep -top {top} -flatten\nmemory_map\nasync2sync\nopt_clean\n"
            f"rename -top gold\nwrite_json {_q(gj)}\nwrite_rtlil {_q(gr)}\n",
            work, tries=tries,
        )
        if not ok:
            return dict(ok=False, proven=0, unproven=-1, gold={}, gate={}, log=log)

        ok, log = run_yosys(
            f"{read_gate}\nprep -top {top} -flatten\nmemory_map\nasync2sync\nopt_clean\n"
            f"setattr -unset init w:*\nrename -top gate\nwrite_json {_q(hj)}\nwrite_rtlil {_q(hr)}\n",
            work, tries=tries,
        )
        if not ok:
            return dict(ok=False, proven=0, unproven=-1, gold={}, gate={}, log=log)

        gold_ports = _ports(gj, "gold")
        gate_ports = _ports(hj, "gate")
        g_sig = {k.lower(): (info["direction"], len(info["bits"])) for k, info in gold_ports.items()}
        h_sig = {k.lower(): (info["direction"], len(info["bits"])) for k, info in gate_ports.items()}
        if gold_reset is not None:
            if h_sig.get(reset.lower()) != ("input", 1) or reset.lower() in g_sig:
                return dict(ok=False, proven=0, unproven=-1, gold={}, gate={},
                            log=f"gate needs the extra 1-bit input {reset!r} that gold lacks")
            if g_sig.get(gold_reset.lower()) != ("input", 1):
                return dict(ok=False, proven=0, unproven=-1, gold={}, gate={},
                            log=f"gold reset input {gold_reset!r} (1-bit) not found")
            soft = gold_reset if gate_soft_reset == "" else gate_soft_reset
            want = {k: v for k, v in g_sig.items()
                    if k not in (gold_reset.lower(), V3_GOLD_HARD_RESET)}
            want[reset.lower()] = ("input", 1)
            if soft:
                want[soft.lower()] = ("input", 1)
            if h_sig != want:
                return dict(ok=False, proven=0, unproven=-1, gold={}, gate={},
                            log=f"Port mismatch between gold and gate: gold={g_sig} gate={h_sig}")
            if g_sig.get(clk.lower()) != ("input", 1):
                return dict(ok=False, proven=0, unproven=-1, gold={}, gate={},
                            log=f"Clock input port {clk!r} (1-bit) not found in {list(gold_ports)}")
            wrap_path = os.path.join(work, "v3_wrap.v")
            with open(wrap_path, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(_build_v3_split_wrapper(gold_ports, gate_ports, clk, reset, gold_reset, qualify,
                                                 gate_soft=soft, undef_equal=undef_equal))
            rst_list = [f"-set-at {t} in_{reset.lower()} 0" for t in range(1, reset_clocks + 1)]
            if initial_reset_only:
                rst_list.extend(
                    f"-set-at {t} in_{reset.lower()} 1"
                    for t in range(reset_clocks + 1, int(maxsteps) + int(reset_clocks) + 1)
                )
            rst_steps = " ".join(rst_list)
            extra = []
            if maxsteps is not None:
                extra.append(f"-maxsteps {int(maxsteps)}")
            if timeout is not None:
                extra.append(f"-timeout {int(timeout)}")
            extra_str = (" " + " ".join(extra)) if extra else ""
            ok, log = run_yosys(
                f"read_rtlil {_q(gr)}\nread_rtlil {_q(hr)}\n"
                f"read_verilog -formal {_q(wrap_path)}\n"
                f"prep -top v3_top -flatten\n"
                f"chformal -lower\n"
                f"sat -verify {sat_mode} -prove-asserts -set-assumes -set-init-undef -set-def-inputs "
                f"{rst_steps} -seq {int(reset_clocks)}{extra_str} v3_top\n",
                work, tries=tries, ghdl=False,
            )
            if baseonly:
                sat_ok = ok and f"proved base case for {int(maxsteps)} steps: SUCCESS!" in log
            else:
                sat_ok = ok and "Induction step proven: SUCCESS!" in log
            if sat_ok:
                proven, unproven = 1, 0
            elif "FAIL!" in log or "Called with -verify and proof did fail" in log:
                proven, unproven = 0, 1
            else:
                proven, unproven = 0, -1
            res = dict(ok=sat_ok, proven=proven, unproven=unproven, bounded=bool(baseonly),
                       gold={}, gate={}, log=log)
            if synth and sat_ok:
                _synth_both(res, top, read_gold, read_gate, work, tries)
            return res
        if g_sig != h_sig:
            return dict(ok=False, proven=0, unproven=-1, gold={}, gate={},
                        log=f"Port mismatch between gold and gate: gold={g_sig} gate={h_sig}")
        if any(d == "inout" for d, _ in g_sig.values()):
            return dict(ok=False, proven=0, unproven=-1, gold={}, gate={},
                        log="inout ports are not supported by V3 miter")

        clk_matches = [p for p, info in gold_ports.items()
                       if p.lower() == clk.lower() and info["direction"] == "input" and len(info["bits"]) == 1]
        rst_matches = [p for p, info in gold_ports.items()
                       if p.lower() == reset.lower() and info["direction"] == "input" and len(info["bits"]) == 1]
        if not clk_matches:
            return dict(ok=False, proven=0, unproven=-1, gold={}, gate={},
                        log=f"Clock input port {clk!r} (1-bit) not found in {list(gold_ports)}")
        if not rst_matches:
            return dict(ok=False, proven=0, unproven=-1, gold={}, gate={},
                        log=f"Reset input port {reset!r} (1-bit) not found in {list(gold_ports)}")
        clk_port, rst_port = clk_matches[0], rst_matches[0]

        if qualify:
            for data_port, valid_port in qualify.items():
                d_info = g_sig.get(data_port.lower())
                v_info = g_sig.get(valid_port.lower())
                if not d_info or d_info[0] != "output":
                    return dict(ok=False, proven=0, unproven=-1, bounded=bool(baseonly), gold={}, gate={},
                                log=f"qualify data port {data_port!r} is not an output of {top!r}")
                if not v_info or v_info[0] != "output" or v_info[1] < 1 or (d_info[1] % v_info[1]) != 0:
                    return dict(ok=False, proven=0, unproven=-1, bounded=bool(baseonly), gold={}, gate={},
                                log=f"qualify valid port {valid_port!r} ({v_info}) is incompatible with {data_port!r} ({d_info}) of {top!r}")

        wrap_path = os.path.join(work, "v3_wrap.v")
        with open(wrap_path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(_build_v3_wrapper(gold_ports, clk_port, rst_port, reset_active, qualify=qualify))

        rename = _port_renames(gold_ports, gate_ports)
        cd_block = f"cd gate\n{rename}\ncd ..\n" if rename else ""
        rst_list = [f"-set-at {t} in_{rst_port} {reset_active}" for t in range(1, reset_clocks + 1)]
        if initial_reset_only:
            rst_list.extend(
                f"-set-at {t} in_{rst_port} {1 - reset_active}"
                for t in range(reset_clocks + 1, int(maxsteps) + int(reset_clocks) + 1)
            )
        rst_steps = " ".join(rst_list)
        extra = []
        if maxsteps is not None:
            extra.append(f"-maxsteps {int(maxsteps)}")
        if timeout is not None:
            extra.append(f"-timeout {int(timeout)}")
        extra_str = (" " + " ".join(extra)) if extra else ""
        miter_opts = "-equiv -ignore_gold_x -make_outcmp -make_outputs -flatten" if qualify else "-equiv -flatten"

        ok, log = run_yosys(
            f"read_rtlil {_q(gr)}\nread_rtlil {_q(hr)}\n"
            f"{cd_block}"
            f"miter {miter_opts} gold gate miter_core\n"
            f"read_verilog -formal {_q(wrap_path)}\n"
            f"prep -top v3_top -flatten\n"
            f"chformal -lower\n"
            f"sat -verify {sat_mode} -prove-asserts -set-assumes -set-init-undef -set-def-inputs "
            f"{rst_steps} -seq {int(reset_clocks)}{extra_str} v3_top\n",
            work, tries=tries, ghdl=False,
        )
        if baseonly:
            sat_ok = ok and f"proved base case for {int(maxsteps)} steps: SUCCESS!" in log
        else:
            sat_ok = ok and "Induction step proven: SUCCESS!" in log
        if sat_ok:
            proven, unproven = 1, 0
        elif "FAIL!" in log or "Called with -verify and proof did fail" in log:
            proven, unproven = 0, 1
        else:
            proven, unproven = 0, -1

        res = dict(ok=sat_ok, proven=proven, unproven=unproven, bounded=bool(baseonly),
                   gold={}, gate={}, log=log)
        if synth and sat_ok:
            _synth_both(res, top, read_gold, read_gate, work, tries)
        return res


def format_label(params, hex_keys=None):
    """Format a parameter dict into a stable sweep log label."""
    if not params:
        return "defaults"
    parts = []
    for k, v in params.items():
        val = v[0]
        if hex_keys is not None:
            use_hex = k in hex_keys
        else:
            use_hex = isinstance(val, int) and not isinstance(val, bool) and val > 9
        parts.append(f"{k}={val:#x}" if use_hex else f"{k}={val}")
    return " ".join(parts)


_DONE_RE = re.compile(r"\[\S+\] (PROVEN|FAILED) -?\d+/(-?\d+) .*\| (.*)$")


def done_labels(log):
    """Return finished parameter labels from an existing sweep log (`0/-1` crashes are excluded)."""
    done = set()
    if log and os.path.exists(log):
        with open(log, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                m = _DONE_RE.match(line.strip())
                if m and int(m.group(2)) >= 0:
                    done.add(m.group(3))
    return done


def _sweep_worker(task):
    worker, params = task
    return params, worker(params)


def sweep(worker, param_sets, *, label_fn=None, jobs=None, log=None, resume=False):
    """V2: Run `worker(params)` across `param_sets` in parallel, with crash retry and resume."""
    label_fn = label_fn or format_label
    all_sets = list(param_sets)
    total = len(all_sets)
    done = done_labels(log) if resume else set()
    sets = [p for p in all_sets if label_fn(p) not in done]
    print(f"sweep: {total} sets, {len(done)} already in {log}, {len(sets)} to run", flush=True)

    failed, differ, worst = [], [], 0.0
    workers = jobs or os.cpu_count() or 1
    out = open(log, "a" if resume else "w", encoding="utf-8", newline="\n") if log else None
    try:
        def results():
            crashed = []
            if workers > 1 and len(sets) > 1:
                with Pool(workers) as pool:
                    for params, r in pool.imap_unordered(_sweep_worker, [(worker, p) for p in sets]):
                        if r["unproven"] < 0:
                            crashed.append(params)
                        else:
                            yield params, r
            else:
                for params in sets:
                    r = worker(params)
                    if r["unproven"] < 0:
                        crashed.append(params)
                    else:
                        yield params, r
            for params in crashed:
                yield params, worker(params)

        for n, (params, r) in enumerate(results(), 1):
            label = label_fn(params)
            v, h = r.get("gold") or {}, r.get("gate") or {}
            same = all(v.get(k, 0) == h.get(k, 0) for k in STRUCT_KEYS)
            vc, hc = r.get("gold_cyclonev") or {}, r.get("gate_cyclonev") or {}
            d = (h.get("LUT", 0) - v.get("LUT", 0)) / max(v.get("LUT", 1), 1) * 100
            worst = max(worst, d)
            line = (
                f"[{n}/{len(sets)}] {'PROVEN' if r['ok'] else 'FAILED'} {r['proven']}/{r['unproven']} "
                f"LUT {v.get('LUT')}->{h.get('LUT')} ({d:+.1f}%) FF {v.get('FF')}->{h.get('FF')}"
                f" CV-LUT {vc.get('LUT')}->{hc.get('LUT')}"
                f"{'' if same else ' RESOURCES DIFFER'} | {label}"
            )
            print(line, flush=True)
            if out:
                out.write(line + "\n")
                out.flush()
            if not r["ok"]:
                failed.append(label)
            elif not same:
                differ.append(label)
    finally:
        if out:
            out.close()

    print(
        f"sweep: {len(sets) - len(failed)}/{len(sets)} proven in this run, worst LUT difference {worst:+.1f}%, "
        f"FF / CARRY / RAM counts differ in {len(differ)}"
    )
    for f in differ:
        print("RESOURCES DIFFER:", f)
    for f in failed:
        print("FAILED:", f)
    return dict(
        ok=not failed,
        total=total,
        skipped=len(done),
        ran=len(sets),
        passed=len(sets) - len(failed),
        failed=failed,
        differ=differ,
        worst_lut_diff=worst,
    )


def _parse_param(spec):
    """Parse CLI parameter spec: NAME=B:1, NAME=N:4, NAME=U:32:0xC2, or NAME=4."""
    if "=" not in spec:
        raise argparse.ArgumentTypeError(f"Invalid --param {spec!r}; expected NAME=VALUE")
    name, raw = spec.split("=", 1)
    if raw.startswith("B:"):
        v = raw[2:].strip().lower()
        if v in ("1", "true", "yes"):
            return name, B(1)
        if v in ("0", "false", "no"):
            return name, B(0)
        raise argparse.ArgumentTypeError(f"Invalid boolean param {spec!r}")
    if raw.startswith("U:"):
        parts = raw.split(":", 2)
        if len(parts) != 3:
            raise argparse.ArgumentTypeError(f"Invalid vector param {spec!r}; expected NAME=U:WIDTH:INT")
        return name, U(int(parts[2], 0), int(parts[1], 0))
    if raw.startswith("N:"):
        return name, N(int(raw[2:], 0))
    return name, N(int(raw, 0))


def _decode_param_dict(raw):
    out = {}
    for k, v in raw.items():
        if isinstance(v, list) and len(v) == 2:
            out[k] = (v[0], v[1])
        elif isinstance(v, bool):
            out[k] = B(v)
        elif isinstance(v, int):
            out[k] = N(v)
        elif isinstance(v, str) and v.startswith(("B:", "U:", "N:")):
            _, parsed = _parse_param(f"{k}={v}")
            out[k] = parsed
        else:
            raise ValueError(f"Unsupported parameter entry for {k!r}: {v!r}")
    return out


def _print_result(mode, top, params, r):
    label = format_label(params)
    extra = f", initial values differ: {r['inits']}" if r.get("inits") else ""
    print(f"{mode} {top} [{label}]: {'PROVEN' if r['ok'] else 'FAILED'} - "
          f"{r['proven']} proven, {r['unproven']} unproven{extra}")
    if r.get("gold"):
        keys = ("LUT", "FF", "CARRY", "RAM")
        print("    Gold " + "  ".join(f"{k} {r['gold'].get(k, 0)}" for k in keys))
        print("    Gate " + "  ".join(f"{k} {r['gate'].get(k, 0)}" for k in keys))
    if not r["ok"]:
        print(r["log"][-3000:])


def main(argv=None):
    parser = argparse.ArgumentParser(description="Shared HDL verification tool (V1, V2, V3).")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p1 = sub.add_parser("v1", help="V1: 1:1 Verilog gold vs VHDL gate equivalence")
    p1.add_argument("--top", required=True)
    p1.add_argument("--gold", nargs="+", required=True, help="Verilog gold source files")
    p1.add_argument("--gate", nargs="+", required=True, help="VHDL gate source files")
    p1.add_argument("--param", action="append", default=[], help="Generic/param: K=B:1 | K=N:4 | K=U:32:0xC2")
    p1.add_argument("--method", choices=("equiv", "miter"), default="equiv")
    p1.add_argument("--reset", default=None, help="Reset port name for --method miter")
    p1.add_argument("--reset-active", type=int, choices=(0, 1), default=0)
    p1.add_argument("--seq", type=int, default=1)
    p1.add_argument("--no-synth", action="store_true")
    p1.add_argument("--maxsteps", type=int, default=None)
    p1.add_argument("--timeout", type=int, default=None)

    p3 = sub.add_parser("v3", help="V3: 1:1 VHDL gold vs async-reset VHDL gate miter")
    p3.add_argument("--top", required=True)
    p3.add_argument("--gold", nargs="+", required=True, help="1:1 VHDL gold source files")
    p3.add_argument("--gate", nargs="+", required=True, help="Reset-refactored VHDL gate source files")
    p3.add_argument("--param", action="append", default=[], help="Generic: K=B:1 | K=N:4 | K=U:32:0xC2")
    p3.add_argument("--clk", default="clk")
    p3.add_argument("--reset", default="rst_n")
    p3.add_argument("--reset-active", type=int, choices=(0, 1), default=0)
    p3.add_argument("--reset-clocks", type=int, default=2)
    p3.add_argument("--synth", action="store_true")
    p3.add_argument("--maxsteps", type=int, default=None)
    p3.add_argument("--timeout", type=int, default=None)

    p2 = sub.add_parser("v2", help="V2: parallel resumable parameter sweep")
    p2.add_argument("--top", required=True)
    p2.add_argument("--gold", nargs="+", required=True)
    p2.add_argument("--gate", nargs="+", required=True)
    p2.add_argument("--params-json", required=True, help="JSON file containing a list of parameter dicts")
    p2.add_argument("--mode", choices=("v1", "v3"), default="v1")
    p2.add_argument("--sweep", default=None, help="Path to sweep log file")
    p2.add_argument("--resume", action="store_true")
    p2.add_argument("--jobs", type=int, default=None)
    p2.add_argument("--no-synth", action="store_true")
    p2.add_argument("--clk", default="clk")
    p2.add_argument("--reset", default="rst_n")
    p2.add_argument("--reset-active", type=int, choices=(0, 1), default=0)
    p2.add_argument("--reset-clocks", type=int, default=2)

    args = parser.parse_args(argv)
    if args.cmd == "v1":
        params = dict(_parse_param(s) for s in args.param)
        r = check_v1(
            args.top, args.gold, args.gate, params,
            synth=not args.no_synth, method=args.method,
            reset=args.reset, reset_active=args.reset_active,
            seq=args.seq, maxsteps=args.maxsteps, timeout=args.timeout,
        )
        _print_result("V1", args.top, params, r)
        return 0 if r["ok"] else 1

    if args.cmd == "v3":
        params = dict(_parse_param(s) for s in args.param)
        r = check_v3(
            args.top, args.gold, args.gate, params,
            clk=args.clk, reset=args.reset, reset_active=args.reset_active,
            reset_clocks=args.reset_clocks, synth=args.synth,
            maxsteps=args.maxsteps, timeout=args.timeout,
        )
        _print_result("V3", args.top, params, r)
        return 0 if r["ok"] else 1

    with open(args.params_json, encoding="utf-8") as fh:
        param_sets = [_decode_param_dict(item) for item in json.load(fh)]
    if args.mode == "v1":
        worker = functools.partial(check_v1, args.top, args.gold, args.gate, synth=not args.no_synth)
    else:
        worker = functools.partial(
            check_v3, args.top, args.gold, args.gate,
            clk=args.clk, reset=args.reset, reset_active=args.reset_active,
            reset_clocks=args.reset_clocks, synth=not args.no_synth,
        )
    res = sweep(worker, param_sets, jobs=args.jobs, log=args.sweep, resume=args.resume)
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
