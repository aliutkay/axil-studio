#!/usr/bin/env python3
"""Prove that the VHDL-93 translation of the uart IP behaves exactly like the Verilog original.

    python3 ips/uart/vhdl/equiv.py              # every module, every parameter set
    python3 ips/uart/vhdl/equiv.py txuart_v2    # one module
    python3 ips/uart/vhdl/equiv.py --sweep      # axiluart_phy with every FIFO depth x pin set (288)

For each module and parameter set, Yosys reads the Verilog original (gold) and the VHDL
translation through GHDL (gate) with the same parameter values, and:

1. equiv_make / equiv_simple / equiv_induct: every output and every register that has the same
   name in both is proven equal by induction (from any state in which the matched registers are
   equal, they stay equal and the outputs are equal). A register found in only one of the two is
   left free, so the proof holds whatever it holds.
2. The initial values (Verilog `initial`, VHDL signal defaults) of the registers found in both
   are compared: with 1. this makes the two designs equal from power-up on.
3. synth_xilinx: LUT / FF / CARRY / RAM counts of both, side by side.

Needs Yosys with the GHDL plugin (`yosys -m ghdl`). Exit code 0 = every proof passed.
"""
import json
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
IP = os.path.dirname(HERE)
ROOT = os.path.dirname(os.path.dirname(IP))
V = os.path.join(ROOT, "hdl", "v2005")


def _v(*names):
    out = []
    for n in names:
        out.append(os.path.join(IP, "hdl", n) if os.path.exists(os.path.join(IP, "hdl", n))
                   else os.path.join(V, "wbuart32", n) if os.path.exists(os.path.join(V, "wbuart32", n))
                   else os.path.join(V, "common", n))
    return out


def _h(*names):
    return [os.path.join(HERE, n) for n in names]


# A parameter value: (Verilog value, VHDL value). B(x) for a boolean generic, U(x, w) for a
# std_logic_vector generic of width w, N(x) for a natural.
def B(x):
    return (int(bool(x)), "true" if x else "false")


def U(x, w):
    return (x, format(x, f"0{w}b"))


def N(x):
    return (x, str(x))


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


def _generics(params):
    return " ".join(f"-g{k}={v[1]}" for k, v in params.items())


def _chparams(top, params):
    return "\n".join(f"chparam -set {k} {v[0]} {top}" for k, v in params.items())


def _read_gold(top, mod, params):
    return "\n".join([f"read_verilog -D SYNTHESIS {' '.join(mod['verilog'])}",
                      _chparams(top, params), f"hierarchy -top {top}"])


def _read_gate(top, mod, params):
    return f"ghdl --std=93c {_generics(params)} {' '.join(mod['vhdl'])} -e {top}"


def _yosys(script, work, tries=4):
    """Run a Yosys script. GHDL 4.1 now and then stops with an internal error ("GHDL Bug occurred",
    CONSTRAINT_ERROR in elab-vhdl_annotations) on the big FIFOs and works when run again: such a
    run is repeated. It cannot make a proof pass: a netlist GHDL got wrong would not be equivalent."""
    path = os.path.join(work, "run.ys")
    with open(path, "w") as fh:
        fh.write(script)
    for _ in range(tries):
        r = subprocess.run(["yosys", "-m", "ghdl", "-q", "-l", os.path.join(work, "log.txt"), "-s", path],
                           capture_output=True, text=True)
        with open(os.path.join(work, "log.txt")) as fh:
            log = fh.read() + r.stderr
        if r.returncode == 0 or "GHDL Bug occurred" not in log:
            break
    return r.returncode == 0, log


def _inits(path, top):
    with open(path) as fh:
        m = json.load(fh)["modules"][top]
    q = set()                                     # bits driven by a flip-flop
    for c in m["cells"].values():
        if "dff" in c["type"] or "dlatch" in c["type"]:
            q.update(b for b in c["connections"].get("Q", []) if isinstance(b, int))
    bit_init = {}                                 # an initial value belongs to the bits, whatever wire names them
    for v in m["netnames"].values():
        init = v["attributes"].get("init")
        if init:
            init = init if isinstance(init, str) else format(init, f"0{len(v['bits'])}b")
            for b, x in zip(reversed(v["bits"]), init):
                if isinstance(b, int) and x in "01":   # an alias may hold 'x' where another holds the value
                    bit_init[b] = x
    out = {}
    for n, v in m["netnames"].items():
        if not n.startswith("$") and v["bits"] and all(b in q for b in v["bits"]):
            bits = [bit_init.get(b) for b in reversed(v["bits"])]
            out[n.lower()] = None if any(x is None for x in bits) else "".join(bits)
    return out


def _stat(log):
    cells = {}
    for name, count in re.findall(r"^\s+(LUT\d|FD\w+|CARRY\d|RAM\w+|MUXF\d|SRL\w+)\s+(\d+)\s*$", log, re.M):
        cells[name] = cells.get(name, 0) + int(count)
    cells["LUT"] = sum(v for k, v in cells.items() if re.fullmatch(r"LUT\d", k))
    cells["FF"] = sum(v for k, v in cells.items() if k.startswith("FD"))
    return cells


def _names(path, top):
    with open(path) as fh:
        return [n for n in json.load(fh)["modules"][top]["netnames"] if not n.startswith("$")]


def _esc(name):
    return "\\" + name if not name.startswith("\\") else name


def check(top, params, synth=True):
    """Prove one module with one parameter set; returns dict(ok, proven, unproven, inits, gold, gate, log)."""
    mod = MODULES[top]
    with tempfile.TemporaryDirectory(prefix="uart_equiv_") as work:
        gj, hj = os.path.join(work, "gold.json"), os.path.join(work, "gate.json")
        gr, hr = os.path.join(work, "gold.il"), os.path.join(work, "gate.il")
        # pass 1: both designs as flat netlists (memories as flip-flops)
        for read, js, il in ((_read_gold(top, mod, params), gj, gr), (_read_gate(top, mod, params), hj, hr)):
            ok, log = _yosys(f"{read}\nprep -top {top} -flatten\nmemory_map\nopt_clean\n"
                             f"write_json {js}\nwrite_rtlil {il}\n", work)
            if not ok:
                return dict(ok=False, proven=0, unproven=-1, inits=[], gold={}, gate={}, log=log)
        # GHDL writes every VHDL name in lower case: give the VHDL wires the Verilog spelling
        gold_names = {n.lower(): n for n in _names(gj, top)}
        renames = [(n, gold_names[n.lower()]) for n in _names(hj, top)
                   if n.lower() in gold_names and gold_names[n.lower()] != n]
        rename = "\n".join(f"rename {_esc(a)} {_esc(b)}" for a, b in renames)
        # pass 2: match the registers and outputs by name, prove them equal by induction
        ok, log = _yosys(f"""
read_rtlil {gr}
rename {top} gold
read_rtlil {hr}
rename {top} gate
cd gate
{rename}
cd ..
equiv_make gold gate equiv
hierarchy -top equiv
equiv_simple -seq 5
equiv_induct -seq 5
tee -o {work}/status.txt equiv_status
""", work)
        status = open(os.path.join(work, "status.txt")).read() if os.path.exists(os.path.join(work, "status.txt")) else ""
        m = re.search(r"Of those cells (\d+) are proven and (\d+) are unproven", status)
        proven, unproven = (int(m.group(1)), int(m.group(2))) if m else (0, -1)
        gi, hi = _inits(gj, top), _inits(hj, top)
        # a register with an initial value in the Verilog must have the same one in the VHDL
        bad_init = [(n, gi[n], hi[n]) for n in sorted(set(gi) & set(hi)) if gi[n] is not None and gi[n] != hi[n]]
        res = dict(ok=ok and unproven == 0 and proven > 0 and not bad_init, proven=proven, unproven=unproven,
                   inits=bad_init, gold={}, gate={}, log=log if not ok else status)
        if synth and res["ok"]:
            for side, read in (("gold", _read_gold(top, mod, params)), ("gate", _read_gate(top, mod, params))):
                _yosys(f"{read}\nsynth_xilinx -top {top} -flatten -noiopad\ntee -o {work}/{side}.txt stat\n", work)
                res[side] = _stat(open(os.path.join(work, f"{side}.txt")).read())
        return res


def main(tops=None):
    failed = []
    for top in tops or MODULES:
        for i, params in enumerate(MODULES[top]["params"]):
            r = check(top, params)
            label = ", ".join(f"{k}={v[0]:#x}" if isinstance(v[0], int) and v[0] > 9 else f"{k}={v[0]}"
                              for k, v in params.items()) or "defaults"
            print(f"{top} [{label}]: {'PROVEN' if r['ok'] else 'FAILED'} - {r['proven']} proven, "
                  f"{r['unproven']} unproven" + (f", initial values differ: {r['inits']}" if r["inits"] else ""))
            if r["gold"]:
                keys = ("LUT", "FF", "CARRY4", "RAM32M", "RAM64M", "MUXF7", "MUXF8")
                print("    Verilog " + "  ".join(f"{k} {r['gold'].get(k, 0)}" for k in keys))
                print("    VHDL    " + "  ".join(f"{k} {r['gate'].get(k, 0)}" for k in keys))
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
    import random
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


def _sweep_one(params):
    r = check("axiluart_phy", params)
    return params, r


def _label(params):
    return " ".join(f"{k}={v[0]:#x}" if k in ("INITIAL_SETUP", "DEF_CTRL", "DEF_TIMING") else f"{k}={v[0]}"
                    for k, v in params.items())


def _done_labels(log):
    # Sets with a finished result in an earlier log (Yosys crashes, "0/-1", are run again).
    import re
    done = set()
    if log and os.path.exists(log):
        for line in open(log):
            m = re.match(r"\[\S+\] (PROVEN|FAILED) -?\d+/(-?\d+) .*\| (.*)$", line.strip())
            if m and int(m.group(2)) >= 0:
                done.add(m.group(3))
    return done


def sweep(jobs=None, log=None, resume=False):
    from multiprocessing import Pool
    sets = sweep_sets()
    total = len(sets)
    done = _done_labels(log) if resume else set()
    sets = [p for p in sets if _label(p) not in done]
    print(f"sweep: {total} sets, {len(done)} already in {log}, {len(sets)} to run", flush=True)
    failed, differ, worst = [], [], 0.0
    out = open(log, "a" if resume else "w") if log else None

    def results():
        crashed = []                # Yosys stopped (out of memory with several big FIFOs at once)
        with Pool(jobs or os.cpu_count()) as pool:
            for params, r in pool.imap_unordered(_sweep_one, sets):
                if r["unproven"] < 0:
                    crashed.append(params)
                else:
                    yield params, r
        for params in crashed:      # again, one at a time
            yield _sweep_one(params)

    for n, (params, r) in enumerate(results(), 1):
        label = _label(params)
        v, h = r["gold"] or {}, r["gate"] or {}
        same = all(v.get(k, 0) == h.get(k, 0) for k in ("FF", "CARRY4", "RAM32M", "RAM64M"))
        d = (h.get("LUT", 0) - v.get("LUT", 0)) / max(v.get("LUT", 1), 1) * 100
        worst = max(worst, d)
        line = (f"[{n}/{len(sets)}] {'PROVEN' if r['ok'] else 'FAILED'} {r['proven']}/{r['unproven']} "
                f"LUT {v.get('LUT')}->{h.get('LUT')} ({d:+.1f}%) FF {v.get('FF')}->{h.get('FF')}"
                f"{'' if same else ' RESOURCES DIFFER'} | {label}")
        print(line, flush=True)
        if out:
            out.write(line + "\n")
            out.flush()
        if not r["ok"]:
            failed.append(label)
        elif not same:              # proven equal: the synthesis merged flip-flops in one and not the other
            differ.append(label)
    print(f"sweep: {len(sets) - len(failed)}/{len(sets)} proven in this run, worst LUT difference {worst:+.1f}%, "
          f"FF / CARRY / LUTRAM counts differ in {len(differ)}")
    for f in differ:
        print("RESOURCES DIFFER:", f)
    for f in failed:
        print("FAILED:", f)
    return 1 if failed else 0


if __name__ == "__main__":
    if sys.argv[1:2] == ["--sweep"]:
        # equiv.py --sweep [LOG] [--resume] [--jobs N]
        a = sys.argv[2:]
        jobs = int(a[a.index("--jobs") + 1]) if "--jobs" in a else None
        pos = [x for i, x in enumerate(a) if not x.startswith("--") and (i == 0 or a[i - 1] != "--jobs")]
        sys.exit(sweep(jobs=jobs, log=pos[0] if pos else None, resume="--resume" in a))
    sys.exit(main(sys.argv[1:] or None))
