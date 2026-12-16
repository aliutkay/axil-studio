"""uart IP, VHDL-93 sources (ips/uart/vhdl): the same hardware as the Verilog ones.

1. Formal equivalence: every module, with several parameter sets, is proven cycle by cycle equal to its
   Verilog original (Yosys equiv_make / equiv_simple / equiv_induct, see ips/uart/vhdl/equiv.py),
   initial values of the flip-flops included.
2. Resources: synth_xilinx gives the same FF / CARRY / LUTRAM counts and about the same LUT count
   (the LUT mapper does not see the same netlist shape, so a few LUTs either way are normal).
3. Strict VHDL-93: GHDL analyses and elaborates the files with --std=93 and no warnings.
4. Simulation: the netlist GHDL makes from the VHDL passes the Verilog testbenches of the IP.
"""

import os
import re
import shutil
import subprocess
import sys

import pytest

from tests.conftest import needs_iverilog

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VHDL = os.path.join(ROOT, "ips", "uart", "vhdl")
TB = os.path.join(ROOT, "ips", "uart", "tests", "tb")
sys.path.insert(0, VHDL)
import equiv  # noqa: E402

ORDER = ["skidbuffer.vhd", "ufifo.vhd", "rxuart.vhd", "txuart_v2.vhd", "axiluart_v2.vhd",
         "uart_phy_adapter.vhd", "axiluart_phy.vhd"]


def _have_ghdl_plugin():
    if not shutil.which("yosys"):
        return False
    r = subprocess.run(["yosys", "-m", "ghdl", "-q", "-p", "help ghdl"], capture_output=True, text=True)
    return r.returncode == 0


HAS_PLUGIN = _have_ghdl_plugin()
needs_plugin = pytest.mark.skipif(not HAS_PLUGIN, reason="Yosys with the GHDL plugin (yosys -m ghdl) not installed")

CASES = [(top, i) for top in equiv.MODULES for i in range(len(equiv.MODULES[top]["params"]))]

# LUT tolerance for every module: the VHDL may use at most 5 % (+4) more LUTs than the Verilog.
LUT_TOLERANCE = 1.05
# Known, reported exceptions: module -> (largest accepted ratio, reason). A case inside the
# exception bound is reported as an expected failure (xfail), so the difference stays visible
# in every test run; a case above it fails. Do not raise LUT_TOLERANCE instead.
LUT_KNOWN_DIFF = {
    "txuart_v2": (1.15, "Yosys 0.72 synth_xilinx maps the VHDL to about 13 % more LUTs (112 vs 99) "
                        "than the Verilog; FF and CARRY4 counts are equal and the logic is proven "
                        "equivalent. With Yosys 0.33 the difference was within 5 %."),
}


@needs_plugin
@pytest.mark.parametrize("top, i", CASES, ids=[f"{t}-{i}" for t, i in CASES])
def test_vhdl_is_equivalent_to_verilog(top, i):
    r = equiv.check(top, equiv.MODULES[top]["params"][i])
    assert r["ok"], f"{r['proven']} proven, {r['unproven']} unproven, initial values {r['inits']}\n" + r["log"][-3000:]
    v, h = r["gold"], r["gate"]
    for k in ("FF", "CARRY4", "RAM32M", "RAM64M"):
        assert h.get(k, 0) == v.get(k, 0), (k, v, h)
    if h["LUT"] <= v["LUT"] * LUT_TOLERANCE + 4:
        return
    if top in LUT_KNOWN_DIFF:
        bound, reason = LUT_KNOWN_DIFF[top]
        assert h["LUT"] <= v["LUT"] * bound + 4, (v, h)
        pytest.xfail(f"LUT {v['LUT']} -> {h['LUT']}: {reason}")
    assert False, (v, h)


@pytest.mark.skipif(not shutil.which("ghdl"), reason="ghdl not installed")
def test_sources_are_strict_vhdl93(tmp_path):
    files = [os.path.join(VHDL, f) for f in ORDER]
    assert sorted(ORDER) == sorted(f for f in os.listdir(VHDL) if f.endswith(".vhd"))
    r = subprocess.run(["ghdl", "-a", "--std=93", "-Wall", f"--workdir={tmp_path}"] + files,
                       capture_output=True, text=True)
    assert r.returncode == 0 and not r.stderr.strip(), r.stderr
    r = subprocess.run(["ghdl", "-e", "--std=93", f"--workdir={tmp_path}", "axiluart_phy"],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def _bits(x, w):
    return format(x, f"0{w}b")


@needs_plugin
@needs_iverilog
@pytest.mark.parametrize("tb, generics, ok", [
    ("tb_axiluart_phy", {"INITIAL_SETUP": _bits(16, 31), "DEF_TIMING": _bits(20 << 16 | 8, 32)}, "PASSED: 0 error(s)"),
    ("tb_formats_loopback", {"INITIAL_SETUP": _bits(16, 31), "LGFLEN": "8", "HAS_RE": "false",
                             "DEF_TIMING": _bits(0, 32)}, "PASSED"),
    ("tb_tx_parity", {"INITIAL_SETUP": _bits(16, 31), "HAS_RE": "false", "DEF_TIMING": _bits(0, 32)},
     "nonstandard parity bits 0/6"),
])
def test_vhdl_netlist_passes_the_testbenches(tmp_path, tb, generics, ok):
    """The generics are those of the testbench's #(...) list, which is removed from its copy."""
    net = tmp_path / "axiluart_phy.v"
    g = " ".join(f"-g{k}={v}" for k, v in generics.items())
    files = " ".join(os.path.join(VHDL, f) for f in ORDER)
    subprocess.run(["yosys", "-m", "ghdl", "-q", "-p",
                    f"ghdl --std=93c {g} {files} -e axiluart_phy; prep -flatten -top axiluart_phy; "
                    f"rename -top axiluart_phy; write_verilog -noattr {net}"],
                   check=True, capture_output=True, text=True, timeout=600)
    with open(os.path.join(TB, f"{tb}.v"), encoding="utf-8") as fh:
        src, n = re.subn(r"axiluart_phy\s*#\([^;]*?\)\s*dut\s*\(", "axiluart_phy dut (", fh.read())
    assert n == 1
    (tmp_path / "tb.v").write_text(src)
    sim = str(tmp_path / "sim")
    subprocess.run(["iverilog", "-g2012", "-o", sim, str(tmp_path / "tb.v"), str(net)], check=True)
    out = subprocess.run(["vvp", "-n", sim], capture_output=True, text=True, timeout=900).stdout
    assert ok in out and "FAIL" not in out, out[-2000:]
