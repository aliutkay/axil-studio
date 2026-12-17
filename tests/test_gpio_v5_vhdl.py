"""V5 (AXI4-Lite protocol + register behavior) formal tests for `axilgpio.vhd` (roadmap step 2.5).

- Representative quick parameter sets (defaults, NIN=0, OPT_SKIDBUFFER=0, OPT_LOWPOWER=1):
  k-induction proof (`mode prove`) and reachability (`mode cover`) via `ips/axilgpio/vhdl/verif/v5_gpio_vhdl.py`
  binding `verif/axil/wb2axip/faxil_slave.v` (`F_OPT_ASYNC_RESET=1`, `F_OPT_INITIAL=0`) and
  port-level register checks to GHDL-elaborated `axilgpio.vhd`.
- Mutation tests: small faults injected into a temporary copy of `axilgpio.vhd` must each make
  V5 fail.

Needs SymbiYosys (`sby`) and Yosys with the GHDL plugin (`yosys -m ghdl`); skipped otherwise.
"""

import importlib.util
import os
import shutil
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VHDL = os.path.join(ROOT, "ips", "axilgpio", "vhdl")
SCRIPTS = os.path.join(ROOT, "scripts")
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)

import hdlproof  # noqa: E402

_spec = importlib.util.spec_from_file_location("v5_gpio_vhdl", os.path.join(VHDL, "verif", "v5_gpio_vhdl.py"))
v5 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(v5)

QUICK_SETS = (0, 2, 3, 4)
QUICK_IDS = [v5.label(v5.PARAMS[i]) for i in QUICK_SETS]

needs_sby = pytest.mark.skipif(
    shutil.which("sby") is None or not hdlproof.have_ghdl_plugin(),
    reason="needs SymbiYosys (sby) and Yosys GHDL plugin",
)


@needs_sby
@pytest.mark.parametrize("i", QUICK_SETS, ids=QUICK_IDS)
def test_v5_prove(i):
    r = v5.check(v5.PARAMS[i], mode="prove")
    assert r["ok"], f"{v5.label(v5.PARAMS[i])}: {r['status']}\n" + r["log"][-3000:]


@needs_sby
@pytest.mark.parametrize("i", QUICK_SETS, ids=QUICK_IDS)
def test_v5_cover(i):
    r = v5.check(v5.PARAMS[i], mode="cover")
    assert r["ok"], f"{v5.label(v5.PARAMS[i])}: {r['status']}\n" + r["log"][-3000:]


@needs_sby
@pytest.mark.parametrize("mut", v5.MUTATIONS, ids=[m[0] for m in v5.MUTATIONS])
def test_v5_mutation_caught(mut):
    r = v5.check_mutation(mut)
    assert r["status"] == "FAIL", f"{mut[0]} ({mut[4]}) was not caught: {r['status']}\n" + r["log"][-2000:]
