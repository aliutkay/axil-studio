"""axilgpio VHDL-93 packed wrapper (`axilgpio_pk.vhd`, roadmap step 2.3):

1. Formal miter proof (SymbiYosys `mode prove` / `abc pdr` + GHDL plugin) against `axilgpio`
   directly for the default generics and 5 non-default generic sets (NOUT 1/32, NIN 0/1/32,
   non-zero DEFAULT_OUTPUT, both OPT_SKIDBUFFER and OPT_LOWPOWER values, and C_AXI_ADDR_WIDTH=8).
2. Wiring and generic-passthrough mutation tests: swapping response bits or dropping
   DEFAULT_OUTPUT pass-through in `axilgpio_pk` makes the miter fail.
3. Strict VHDL-93 analysis (`ghdl -a --std=93 -Wall` with zero warnings) and GHDL elaboration
   across all generic sets plus out-of-range generic rejection.
4. Yosys synthesis (PolarFire and Cyclone V) for defaults: FF count equals `axilgpio`.
"""

import importlib.util
import os
import shutil
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VHDL = os.path.join(ROOT, "ips", "axilgpio", "vhdl")
COMMON = os.path.join(ROOT, "hdl", "vhdl", "common")
SCRIPTS = os.path.join(ROOT, "scripts")
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)

import hdlproof  # noqa: E402

_spec = importlib.util.spec_from_file_location("axilgpio_pk_equiv", os.path.join(VHDL, "verif", "pk_equiv.py"))
pk_equiv = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pk_equiv)

PARAM_IDS = [hdlproof.format_label(p, hex_keys=("DEFAULT_OUTPUT",)) or "defaults" for p in pk_equiv.PARAMS]

needs_sby = pytest.mark.skipif(
    shutil.which("sby") is None or not hdlproof.have_ghdl_plugin(),
    reason="needs SymbiYosys (sby) and Yosys GHDL plugin",
)
needs_ghdl = pytest.mark.skipif(not shutil.which("ghdl"), reason="ghdl not installed")
needs_plugin = pytest.mark.skipif(
    not hdlproof.have_ghdl_plugin(),
    reason="Yosys with the GHDL plugin (yosys -m ghdl) not installed",
)


@needs_sby
@pytest.mark.parametrize("i", range(len(pk_equiv.PARAMS)), ids=PARAM_IDS)
def test_pk_miter_equivalence(i):
    r = pk_equiv.check(pk_equiv.PARAMS[i])
    assert r["ok"], f"{PARAM_IDS[i]}: {r['status']}\n" + r["log"][-3000:]


@needs_sby
def test_pk_miter_catches_wiring_mutation(tmp_path):
    """Swapping BVALID and RVALID in `SLAVE_AXI_RSP` must make the miter fail."""
    src = open(pk_equiv.PK, encoding="utf-8").read()
    good = "                     & s_bvalid\n                     & s_arready\n                     & s_rdata\n                     & s_rresp\n                     & s_rvalid;"
    bad = "                     & s_rvalid\n                     & s_arready\n                     & s_rdata\n                     & s_rresp\n                     & s_bvalid;"
    assert src.count(good) == 1, "mutation anchor not found in axilgpio_pk.vhd"
    mutant = tmp_path / "axilgpio_pk.vhd"
    mutant.write_text(src.replace(good, bad), encoding="utf-8", newline="\n")
    r = pk_equiv.check(pk_equiv.PARAMS[0], pk_file=str(mutant))
    assert r["status"] == "FAIL", f"wiring mutation was not caught: {r['status']}\n" + r["log"][-2000:]


@needs_sby
def test_pk_miter_catches_generic_mutation(tmp_path):
    """Dropping `DEFAULT_OUTPUT` pass-through in `axilgpio_pk` must make the miter fail."""
    src = open(pk_equiv.PK, encoding="utf-8").read()
    good = "DEFAULT_OUTPUT   => DEFAULT_OUTPUT"
    bad = "DEFAULT_OUTPUT   => (others => '0')"
    assert src.count(good) == 1, "generic mutation anchor not found in axilgpio_pk.vhd"
    mutant = tmp_path / "axilgpio_pk.vhd"
    mutant.write_text(src.replace(good, bad), encoding="utf-8", newline="\n")
    r = pk_equiv.check(pk_equiv.PARAMS[1], pk_file=str(mutant))
    assert r["status"] == "FAIL", f"generic mutation was not caught: {r['status']}\n" + r["log"][-2000:]


@needs_ghdl
def test_pk_strict_vhdl93_and_elaboration(tmp_path):
    files = [
        os.path.join(COMMON, "skidbuffer.vhd"),
        os.path.join(VHDL, "axilgpio.vhd"),
        os.path.join(VHDL, "axilgpio_pk.vhd"),
    ]
    for f in files:
        shutil.copy2(f, tmp_path / os.path.basename(f))
    names = [os.path.basename(f) for f in files]
    r = subprocess.run(
        ["ghdl", "-a", "--std=93", "-Wall"] + names,
        cwd=tmp_path,
        capture_output=True,
        text=True,
    )
    assert r.returncode == 0 and not r.stderr.strip(), r.stderr

    for label, p in zip(PARAM_IDS, pk_equiv.PARAMS):
        gen_args = [f"-g{k}={v[1]}" for k, v in p.items()]
        r = subprocess.run(
            ["ghdl", "--synth", "--std=93"] + gen_args + ["axilgpio_pk"],
            cwd=tmp_path,
            capture_output=True,
            text=True,
        )
        assert r.returncode == 0, (label, gen_args, r.stderr)

    for bad_arg in (
        "-gNOUT=0",
        "-gNOUT=33",
        "-gNIN=33",
        "-gC_AXI_ADDR_WIDTH=4",
        "-gC_AXI_ADDR_WIDTH=33",
    ):
        r = subprocess.run(
            ["ghdl", "--synth", "--std=93", bad_arg, "axilgpio_pk"],
            cwd=tmp_path,
            capture_output=True,
            text=True,
        )
        assert r.returncode != 0, f"out-of-range generic unexpectedly elaborated: {bad_arg}"


@needs_plugin
def test_pk_synth_ff_count_equals_direct():
    sc = pk_equiv.synth_compare({})
    for tg in hdlproof.DEFAULT_TARGETS:
        direct = sc.get(f"direct_{tg}")
        pk = sc.get(f"pk_{tg}")
        assert direct and pk, (tg, "missing synthesis report", direct, pk)
        assert direct.get("FF", 0) > 0, (tg, direct)
        assert pk.get("FF") == direct.get("FF"), (tg, "FF mismatch", direct, pk)
