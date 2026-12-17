"""axilxbar VHDL-93 source (hdl/vhdl/interconnect/axilxbar.vhd): the same
hardware as hdl/v2005/interconnect/axilxbar.v (roadmap step 3.1).

1. Formal equivalence (V1): proven cycle by cycle equal to the Verilog original
   for several parameter sets (hdl/vhdl/interconnect/verif/equiv_axilxbar.py over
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

_spec = importlib.util.spec_from_file_location("axilxbar_equiv", os.path.join(VHDL, "verif", "equiv_axilxbar.py"))
equiv = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(equiv)

needs_plugin = pytest.mark.skipif(
    not hdlproof.have_ghdl_plugin(),
    reason="Yosys with the GHDL plugin (yosys -m ghdl) not installed",
)

# Not a tolerance on small differences, only a stop for a gross increase
BLOWUP = 1.5
LONG = os.environ.get("AXIL_LONG_PROOFS") == "1"


@needs_plugin
@pytest.mark.parametrize("i", range(len(equiv.PARAMS)), ids=equiv.PARAM_NAMES)
def test_vhdl_is_equivalent_to_verilog(i):
    if equiv.PARAM_NAMES[i] in equiv.LONG_PARAM_NAMES and not LONG:
        pytest.skip("long proof (> 2 min): set AXIL_LONG_PROOFS=1")
    r = equiv.check(equiv.PARAMS[i])
    assert r["ok"], f"{r['proven']} proven, {r['unproven']} unproven, initial values {r['inits']}\n" + r["log"][-3000:]
    for t in hdlproof.DEFAULT_TARGETS:
        v, h = r["gold_" + t], r["gate_" + t]
        assert v and h, (t, "no synthesis report", v, h)
        for k in ("LUT", "FF", "RAM"):
            assert h.get(k, 0) <= v.get(k, 0) * BLOWUP + 4, (t, k, "resource blow-up", v, h)
        # Yosys (ARI1 / MISTRAL_ALUT_ARITH) maps GHDL's small burst/linger counters and comparators
        # into carry cells instead of LUTs, so check LUT+CARRY combined; individual CARRY counts are
        # reported in hdl/vhdl/README.md.
        assert (h.get("LUT", 0) + h.get("CARRY", 0)) <= (v.get("LUT", 0) + v.get("CARRY", 0)) * BLOWUP + 4, (
            t, "LUT+CARRY", "resource blow-up", v, h
        )


@pytest.mark.skipif(not shutil.which("ghdl"), reason="ghdl not installed")
@pytest.mark.parametrize("folder", ["", "ref"], ids=["reset_refactored", "ref_1to1"])
def test_source_is_strict_vhdl93(tmp_path, folder):
    if folder == "ref":
        files = [
            equiv.skidbuffer_vhdl(),
            os.path.join(VHDL, "ref", "addrdecode.vhd"),
            os.path.join(VHDL, "ref", "axilxbar.vhd"),
        ]
    else:
        files = [
            os.path.join(ROOT, "hdl", "vhdl", "common", "skidbuffer.vhd"),
            os.path.join(VHDL, "addrdecode.vhd"),
            os.path.join(VHDL, "axilxbar.vhd"),
        ]
    names = []
    for f in files:
        name = os.path.basename(f)
        shutil.copy(f, tmp_path / name)
        names.append(name)
    r = subprocess.run(
        ["ghdl", "-a", "--std=93", "-Wall"] + names,
        cwd=tmp_path,
        capture_output=True,
        text=True,
    )
    assert r.returncode == 0 and not r.stderr.strip(), r.stderr
    generic_sets = [
        [],
        [
            "-gNM=1", "-gNS=1", "-gC_AXI_ADDR_WIDTH=8", "-gC_AXI_DATA_WIDTH=8",
            "-gOPT_LOWPOWER=false", "-gOPT_LINGER=0", "-gLGMAXBURST=2",
        ],
        [
            "-gNM=3", "-gNS=2", "-gC_AXI_ADDR_WIDTH=8", "-gC_AXI_DATA_WIDTH=8",
            "-gOPT_LOWPOWER=true", "-gOPT_LINGER=3", "-gLGMAXBURST=3",
        ],
        [
            "-gNM=2", "-gNS=3", "-gC_AXI_ADDR_WIDTH=12", "-gC_AXI_DATA_WIDTH=16",
            "-gOPT_LOWPOWER=true", "-gOPT_LINGER=0", "-gLGMAXBURST=5",
        ],
    ]
    for generics in generic_sets:
        # ghdl --synth elaborates with generics (the mcode backend takes -g only when running)
        r = subprocess.run(
            ["ghdl", "--synth", "--std=93"] + generics + ["axilxbar"],
            cwd=tmp_path,
            capture_output=True,
            text=True,
        )
        assert r.returncode == 0, (generics, r.stderr)


@needs_plugin
def test_array_alias_still_catches_a_wrong_design(tmp_path):
    """Per-element array aliasing in hdlproof must never hide a real difference."""
    src = open(equiv.VHDL[2], encoding="utf-8").read()
    good = "swgrant(N) <= '1';"
    bad = "swgrant(N) <= '0';"
    assert src.count(good) == 1
    mutant = tmp_path / "axilxbar.vhd"
    mutant.write_text(src.replace(good, bad), encoding="utf-8")
    fast_params = equiv.PARAMS[equiv.PARAM_NAMES.index("m1_s1_default_map")]
    r = hdlproof.check_v1(
        "axilxbar",
        equiv.VERILOG,
        [equiv.VHDL[0], equiv.VHDL[1], str(mutant)],
        fast_params,
        synth=False,
    )
    assert not r["ok"] and r["unproven"] > 0, r["log"][-2000:]
