"""axilgpio IP, VHDL-93 source (ips/axilgpio/vhdl/ref): the 1:1 translation equals the Verilog one (roadmap step 2.1).

1. Formal equivalence (V1): proven cycle by cycle equal to the Verilog original for several parameter
   sets (ips/axilgpio/vhdl/verif/equiv.py over scripts/hdlproof.py), initial values included.
2. Resources (PolarFire via synth_microchip, Cyclone V via synth_intel_alm): the same FF / CARRY /
   RAM counts are reported; the test only stops a gross blow-up.
3. Strict VHDL-93: GHDL analyses both the reset-refactored file and ref/ with --std=93 and no warnings.
"""

import importlib.util
import os
import shutil
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VHDL = os.path.join(ROOT, "ips", "axilgpio", "vhdl")
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import hdlproof  # noqa: E402

# Loaded under its own name: ips/uart/vhdl/verif/equiv.py is imported as `equiv` by other tests.
_spec = importlib.util.spec_from_file_location("axilgpio_equiv", os.path.join(VHDL, "verif", "equiv.py"))
equiv = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(equiv)

needs_plugin = pytest.mark.skipif(not hdlproof.have_ghdl_plugin(),
                                  reason="Yosys with the GHDL plugin (yosys -m ghdl) not installed")

# Not a tolerance on small differences, only a stop for a gross increase (see test_uart_vhdl.py)
BLOWUP = 1.5


@needs_plugin
@pytest.mark.parametrize("i", range(len(equiv.PARAMS)),
                         ids=[hdlproof.format_label(p) or "defaults" for p in equiv.PARAMS])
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
    if folder == "ref":
        files = [
            os.path.join(ROOT, "ips", "uart", "vhdl", "ref", "skidbuffer.vhd"),
            os.path.join(VHDL, "ref", "axilgpio.vhd"),
        ]
    else:
        files = [
            os.path.join(ROOT, "hdl", "vhdl", "common", "skidbuffer.vhd"),
            os.path.join(VHDL, "axilgpio.vhd"),
        ]
    for f in files:
        shutil.copy(f, tmp_path / os.path.basename(f))
    names = [os.path.basename(f) for f in files]
    r = subprocess.run(["ghdl", "-a", "--std=93", "-Wall"] + names, cwd=tmp_path, capture_output=True, text=True)
    assert r.returncode == 0 and not r.stderr.strip(), r.stderr
    for generics in (
        [],
        ["-gNIN=0"],
        ["-gNOUT=32", "-gNIN=32", "-gOPT_SKIDBUFFER=false"],
        ["-gOPT_LOWPOWER=true"],
    ):
        # ghdl --synth elaborates with generics (the mcode backend takes -g only when running)
        r = subprocess.run(["ghdl", "--synth", "--std=93"] + generics + ["axilgpio"], cwd=tmp_path,
                           capture_output=True, text=True)
        assert r.returncode == 0, (generics, r.stderr)


@needs_plugin
def test_no_match_still_catches_a_wrong_design(tmp_path):
    """The unpaired skid buffer net (equiv.NO_MATCH) must not hide a real difference."""
    src = open(equiv.VHDL[1], encoding="utf-8").read()
    good = ("r_gpio(k*8+7 downto k*8) <= r_gpio(k*8+7 downto k*8)\n"
            "                                                            or wskd_data(k*8+7 downto k*8);")
    bad = ("if k = 3 then\n"
           "                                    r_gpio(k*8+7 downto k*8) <= r_gpio(k*8+7 downto k*8) xor wskd_data(k*8+7 downto k*8);\n"
           "                                else\n"
           "                                    r_gpio(k*8+7 downto k*8) <= r_gpio(k*8+7 downto k*8) or wskd_data(k*8+7 downto k*8);\n"
           "                                end if;")
    assert src.count(good) == 1
    mutant = tmp_path / "axilgpio.vhd"
    mutant.write_text(src.replace(good, bad), encoding="utf-8")
    params = {"NOUT": hdlproof.N(32), "NIN": hdlproof.N(32), "OPT_LOWPOWER": hdlproof.B(1)}
    r = hdlproof.check_v1("axilgpio", equiv.VERILOG, [equiv.VHDL[0], str(mutant)], params, synth=False,
                          no_match=equiv.NO_MATCH)
    assert not r["ok"] and r["unproven"] > 0, r["log"][-2000:]
