"""uart IP, VHDL-93 sources (ips/uart/vhdl): the same hardware as the Verilog ones.

1. Formal equivalence: every module, with several parameter sets, is proven cycle by cycle equal to its
   Verilog original (Yosys equiv_make / equiv_simple / equiv_induct, see ips/uart/vhdl/verif/equiv.py),
   initial values of the flip-flops included.
2. Resources (target families only: PolarFire via Yosys synth_microchip, the primary count, and
   Cyclone V via synth_intel_alm): no blow-up of LUT / FF / CARRY / RAM; small differences either
   way are normal and reported. Final numbers come from Libero / Quartus (roadmap V8).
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
COMMON = os.path.join(ROOT, "hdl", "vhdl", "common")
TB = os.path.join(ROOT, "ips", "uart", "tests", "tb")
sys.path.insert(0, os.path.join(VHDL, "verif"))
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

# Resource guard: the translation must not blow up the logic. This is not a tolerance on small
# differences (the mappers do not get the same netlist shape and differ either way, and without
# initial values Yosys keeps or removes a few constant flip-flops differently; the counts are
# reported by equiv.py and the docs), only a stop for a gross increase. Equal behaviour is
# shown by the equivalence proof, not by the counts.
BLOWUP = 1.5


def hdlproof_targets():
    return equiv.hdlproof.DEFAULT_TARGETS


@needs_plugin
@pytest.mark.parametrize("top, i", CASES, ids=[f"{t}-{i}" for t, i in CASES])
def test_vhdl_is_equivalent_to_verilog(top, i):
    r = equiv.check(top, equiv.MODULES[top]["params"][i])
    assert r["ok"], f"{r['proven']} proven, {r['unproven']} unproven, initial values {r['inits']}\n" + r["log"][-3000:]
    for t in hdlproof_targets():
        v, h = r["gold_" + t], r["gate_" + t]
        assert v and h, (t, "no synthesis report", v, h)
        for k in ("LUT", "FF", "CARRY", "RAM"):
            assert h.get(k, 0) <= v.get(k, 0) * BLOWUP + 4, (t, k, "resource blow-up", v, h)


@pytest.mark.skipif(not shutil.which("ghdl"), reason="ghdl not installed")
@pytest.mark.parametrize("folder", ["", "ref"], ids=["reset_refactored", "ref_1to1"])
def test_sources_are_strict_vhdl93(tmp_path, folder):
    d = os.path.join(VHDL, folder)
    if folder == "ref":
        order = ORDER
        files = [os.path.join(d, f) for f in order]
        assert sorted(order) == sorted(f for f in os.listdir(d) if f.endswith(".vhd"))
    else:
        local_order = [f for f in ORDER if f != "skidbuffer.vhd"] + ["axiluart_phy_pk.vhd"]
        files = [os.path.join(COMMON, "skidbuffer.vhd")] + [os.path.join(d, f) for f in local_order]
        assert sorted(local_order) == sorted(f for f in os.listdir(d) if f.endswith(".vhd"))
    r = subprocess.run(["ghdl", "-a", "--std=93", "-Wall", f"--workdir={tmp_path}"] + files,
                       capture_output=True, text=True)
    assert r.returncode == 0 and not r.stderr.strip(), r.stderr
    # cwd: ghdl -e writes the executable into the current directory
    r = subprocess.run(["ghdl", "-e", "--std=93", f"--workdir={tmp_path}", "axiluart_phy"],
                       capture_output=True, text=True, cwd=tmp_path)
    assert r.returncode == 0, r.stderr
    if folder == "":
        r = subprocess.run(["ghdl", "-e", "--std=93", f"--workdir={tmp_path}", "axiluart_phy_pk"],
                           capture_output=True, text=True, cwd=tmp_path)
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
    # The GHDL plugin does not accept quoted paths: copy the sources next to the run (the repo
    # path may contain spaces) and pass plain file names.
    for f in ORDER:
        src_dir = COMMON if f == "skidbuffer.vhd" else VHDL
        shutil.copy(os.path.join(src_dir, f), tmp_path / f)
    subprocess.run(["yosys", "-m", "ghdl", "-q", "-p",
                    f"ghdl --std=93c {g} {' '.join(ORDER)} -e axiluart_phy; prep -flatten -top axiluart_phy; "
                    f"rename -top axiluart_phy; write_verilog -noattr axiluart_phy.v"],
                   check=True, capture_output=True, text=True, timeout=600, cwd=tmp_path)
    with open(os.path.join(TB, f"{tb}.v"), encoding="utf-8") as fh:
        src, n = re.subn(r"axiluart_phy\s*#\([^;]*?\)\s*dut\s*\(", "axiluart_phy dut (", fh.read())
    assert n == 1
    (tmp_path / "tb.v").write_text(src)
    sim = str(tmp_path / "sim")
    subprocess.run(["iverilog", "-g2012", "-o", sim, str(tmp_path / "tb.v"), str(net)], check=True)
    out = subprocess.run(["vvp", "-n", sim], capture_output=True, text=True, timeout=900).stdout
    assert ok in out and "FAIL" not in out, out[-2000:]
