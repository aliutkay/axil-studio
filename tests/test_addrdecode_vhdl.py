"""addrdecode VHDL-93 source (hdl/vhdl/interconnect/addrdecode.vhd): the same
hardware as hdl/v2005/interconnect/addrdecode.v (roadmap step 3.1).

1. Formal equivalence (V1): proven cycle by cycle equal to the Verilog original
   for several parameter sets (hdl/vhdl/interconnect/verif/equiv_addrdecode.py over
   scripts/hdlproof.py), initial values included.
2. Resources (PolarFire via synth_microchip, Cyclone V via synth_intel_alm):
   the LUT / FF / CARRY / RAM counts are reported; the test only stops a gross
   blow-up.
3. Strict VHDL-93: GHDL analyses the file with --std=93 -Wall and no warnings,
   and elaborates it with several generic combinations.
"""

import importlib.util
import os
import shutil
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VHDL = os.path.join(ROOT, "hdl", "vhdl", "interconnect")
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import hdlproof  # noqa: E402

_spec = importlib.util.spec_from_file_location("addrdecode_equiv", os.path.join(VHDL, "verif", "equiv_addrdecode.py"))
equiv = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(equiv)

needs_plugin = pytest.mark.skipif(
    not hdlproof.have_ghdl_plugin(),
    reason="Yosys with the GHDL plugin (yosys -m ghdl) not installed",
)

# Not a tolerance on small differences, only a stop for a gross increase
BLOWUP = 1.5


@needs_plugin
@pytest.mark.parametrize("i", range(len(equiv.PARAMS)), ids=equiv.PARAM_NAMES)
def test_vhdl_is_equivalent_to_verilog(i):
    r = equiv.check(equiv.PARAMS[i])
    assert r["ok"], f"{r['proven']} proven, {r['unproven']} unproven, initial values {r['inits']}\n" + r["log"][-3000:]
    for t in hdlproof.DEFAULT_TARGETS:
        v, h = r["gold_" + t], r["gate_" + t]
        assert v and h, (t, "no synthesis report", v, h)
        for k in ("LUT", "FF", "CARRY", "RAM"):
            assert h.get(k, 0) <= v.get(k, 0) * BLOWUP + 4, (t, k, "resource blow-up", v, h)


@pytest.mark.skipif(not shutil.which("ghdl"), reason="ghdl not installed")
@pytest.mark.parametrize("folder", ["", "ref"], ids=["reset_refactored", "ref_1to1"])
def test_source_is_strict_vhdl93(tmp_path, folder):
    src = os.path.join(VHDL, folder, "addrdecode.vhd") if folder else os.path.join(VHDL, "addrdecode.vhd")
    shutil.copy(src, tmp_path / "addrdecode.vhd")
    r = subprocess.run(
        ["ghdl", "-a", "--std=93", "-Wall", "addrdecode.vhd"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
    )
    assert r.returncode == 0 and not r.stderr.strip(), r.stderr
    zero_vec = "0" * 2048
    generic_sets = [
        [],
        ["-gNS=1", "-gAW=12", "-gDW=4", f"-gSLAVE_MASK={zero_vec}"],
        ["-gNS=4", "-gAW=16", "-gDW=8", "-gOPT_REGISTERED=true", "-gOPT_LOWPOWER=true"],
        ["-gNS=4", "-gAW=16", "-gDW=16", f"-gSLAVE_MASK={zero_vec}", "-gOPT_REGISTERED=true"],
    ]
    for generics in generic_sets:
        # ghdl --synth elaborates with generics (the mcode backend takes -g only when running)
        r = subprocess.run(
            ["ghdl", "--synth", "--std=93"] + generics + ["addrdecode"],
            cwd=tmp_path,
            capture_output=True,
            text=True,
        )
        assert r.returncode == 0, (generics, r.stderr)
