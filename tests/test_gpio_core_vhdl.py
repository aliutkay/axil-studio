"""The VHDL GPIO core (ips/axilgpio/core/axilgpio_core.vhd) equals the Verilog core after reset
(ips/axilgpio/core/verif/core_eq.py, k-induction), and small faults in it are caught.
Needs SymbiYosys with the GHDL plugin (oss-cad-suite); skipped without it."""

import os
import shutil
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "ips", "axilgpio", "core", "verif"))
import core_eq as E      # noqa: E402

pytestmark = pytest.mark.skipif(shutil.which("sby") is None, reason="needs SymbiYosys (sby)")


@pytest.mark.parametrize("nin", E.NINS)
def test_vhdl_core_equals_verilog_core(nin):
    r = E.check(nin)
    assert r["ok"], r["status"] + "\n" + r["log"][-3000:]


MUTATIONS = [
    ("active_or", "o_active <= i_mask and i_changed;", "o_active <= i_mask or i_changed;"),
    ("one_stage_sync", "o_pins <= qq_gpio;", "o_pins <= q_gpio;"),
    ("int_not_registered", "o_int <= r_int;", "o_int <= i_irq;"),
    ("sync_reset_value", "q_gpio  <= (others => '0');", "q_gpio  <= (others => '1');"),
]


@pytest.mark.parametrize("mid,old,new", MUTATIONS, ids=[m[0] for m in MUTATIONS])
def test_vhdl_core_mutation_caught(mid, old, new):
    text = open(E.CORE_VHD, encoding="utf-8").read()
    assert text.count(old) == 1, mid
    r = E.check(5, vhdl_text=text.replace(old, new))
    assert r["status"] == "FAIL", f"{mid}: {r['status']}"


@pytest.mark.skipif(shutil.which("ghdl") is None, reason="needs ghdl")
def test_vhdl_core_is_strict_vhdl93(tmp_path):
    r = subprocess.run(["ghdl", "-a", "--std=93", "-Wall", f"--workdir={tmp_path}", E.CORE_VHD],
                       capture_output=True, text=True)
    assert r.returncode == 0 and not r.stderr.strip(), r.stderr
