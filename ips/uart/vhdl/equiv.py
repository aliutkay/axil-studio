#!/usr/bin/env python3
"""Prove that the VHDL-93 translation of the uart IP behaves exactly like the Verilog original.

    python3 ips/uart/vhdl/equiv.py              # every module, every parameter set
    python3 ips/uart/vhdl/equiv.py txuart_v2    # one module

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


def _yosys(script, work):
    path = os.path.join(work, "run.ys")
    with open(path, "w") as fh:
        fh.write(script)
    r = subprocess.run(["yosys", "-m", "ghdl", "-q", "-l", os.path.join(work, "log.txt"), "-s", path],
                       capture_output=True, text=True)
    with open(os.path.join(work, "log.txt")) as fh:
        log = fh.read()
    return r.returncode == 0, log + r.stderr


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
        ok, log = _yosys(f"""
{_read_gold(top, mod, params)}
prep -top {top} -flatten
memory_map
opt_clean
write_json {gj}
write_rtlil {gr}
design -reset
{_read_gate(top, mod, params)}
prep -top {top} -flatten
memory_map
opt_clean
write_json {hj}
write_rtlil {hr}
""", work)
        res = dict(ok=False, proven=0, unproven=-1, inits=[], gold={}, gate={}, log=log)
        if not ok:
            return res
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


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:] or None))
