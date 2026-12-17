"""VHDL-93 1:1 (ref/) and reset-refactor (V3) tests for the hexbus Debug Bridge master.

Covers:
  1. Quick V1 / V2 formal equivalence of `ref/` against Verilog (SymbiYosys + GHDL):
     - All 7 parameterless leaf modules directly against Verilog (`abc pdr`).
     - Representative parameterized sets of `hbauto`, `hbexecaxi`, `rxuartlite`, `txuartlite`.
     - Compositional proofs of `hexbus_axil_top` (vs Verilog) and `hexbus_axil_top_pk`
       (vs Verilog at defaults, and vs direct `ref/hexbus_axil_top.vhd` at narrow AW).
  2. V1 mutation tests (6) against `ref/` and V3 mutation tests (5) against refactored VHDL.
  3. Quick V3 reset-refactor equivalence (`ref/` vs `hdl/vhdl/hexbus/*.vhd`), leaf
     modules directly and `hexbus_axil_top` / `hexbus_axil_top_pk` compositionally.
  4. Resource blow-up guard (`<= 1.5x + 4`) on PolarFire (`eff_LUT = LUT + 2 * MX4`)
     and Cyclone V (`synth_intel_alm`), plus FF/RAM equality for V3.
  5. Strict VHDL-93 analysis (`ghdl -a --std=93 -Wall`), elaboration (`ghdl -e`),
     synthesis elaboration (`ghdl --synth --std=93`) across non-default generics, and
     out-of-range generic rejection on the refactored VHDL.
"""

import importlib.util
import os
import shutil
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VHDL = os.path.join(ROOT, "hdl", "vhdl", "hexbus")
SCRIPTS = os.path.join(ROOT, "scripts")
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)

import hdlproof  # noqa: E402
from hdlproof import B, N  # noqa: E402

_spec = importlib.util.spec_from_file_location("equiv_hexbus", os.path.join(VHDL, "equiv_hexbus.py"))
equiv = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(equiv)

_v3_spec = importlib.util.spec_from_file_location("hexbus_reset_v3", os.path.join(VHDL, "hexbus_reset_v3.py"))
v3 = importlib.util.module_from_spec(_v3_spec)
_v3_spec.loader.exec_module(v3)

needs_sby_ghdl = pytest.mark.skipif(
    not equiv.have_sby_ghdl(),
    reason="SymbiYosys (sby) and Yosys with GHDL plugin (yosys -m ghdl) required",
)
needs_plugin = pytest.mark.skipif(
    not hdlproof.have_ghdl_plugin(),
    reason="Yosys with the GHDL plugin (yosys -m ghdl) not installed",
)
needs_ghdl = pytest.mark.skipif(
    not shutil.which("ghdl"),
    reason="ghdl not installed",
)


QUICK_LEAF_CASES = [
    ("hbdechex", {}, 60, (32,)),
    ("hbpack", {}, 60, (32,)),
    ("hbdeword", {}, 60, (32,)),
    ("hbgenhex", {}, 60, (32,)),
    ("hbidle", {}, 5, (32,)),
    ("hbnewline", {}, 60, (32,)),
    ("hbints", {}, 60, (32,)),
    ("hbauto", {"MAX_SCAN": N(2), "SCAN_AW": N(1)}, 5, (16,)),
    ("hbexecaxi", {}, 60, (32,)),
    ("hbexecaxi", {"ADDRESS_WIDTH": N(6), "OPT_LOWPOWER": B(1)}, 60, (32,)),
    ("rxuartlite", {"TIMER_BITS": N(4), "CLOCKS_PER_BAUD": N(4)}, 60, (32,)),
    ("txuartlite", {"TIMING_BITS": N(4), "CLOCKS_PER_BAUD": N(4)}, 60, (32,)),
    ("txuartlite", {}, 60, (32,)),
]


@needs_sby_ghdl
@pytest.mark.parametrize(
    "mod, params, prove_tmo, bmc_depths",
    QUICK_LEAF_CASES,
    ids=[equiv.case_label(m, p) for m, p, _, _ in QUICK_LEAF_CASES],
)
def test_leaf_equivalence(mod, params, prove_tmo, bmc_depths):
    r = equiv.check_leaf(mod, params, prove_timeout=prove_tmo, bmc_depths=bmc_depths)
    assert r["ok"], f"{r['status']} ({r['engine']})\n{r['log'][-2000:]}"


@needs_sby_ghdl
@pytest.mark.parametrize(
    "params",
    [
        {},
        {"CLK_FREQ_HZ": N(25_000_000), "BAUD_RATE": N(115200), "C_AXI_ADDR_WIDTH": N(16)},
    ],
    ids=["defaults", "25MHz_115200_aw16"],
)
def test_top_compositional_equivalence(params):
    r = equiv.check_top_compositional(params)
    assert r["ok"], f"{r['status']} ({r['engine']})\n{r['log'][-2000:]}"


@needs_sby_ghdl
@pytest.mark.parametrize(
    "params, vs_verilog",
    [
        ({}, True),
        ({"CLK_FREQ_HZ": N(50_000_000), "BAUD_RATE": N(1_000_000), "C_AXI_ADDR_WIDTH": N(8)}, False),
    ],
    ids=["defaults_vs_verilog", "50MHz_1M_aw8_vs_core"],
)
def test_pk_compositional_equivalence(params, vs_verilog):
    r = equiv.check_pk_compositional(params, vs_verilog=vs_verilog)
    assert r["ok"], f"{r['status']} ({r['engine']})\n{r['log'][-2000:]}"


# ---------------------------------------------------------------------------
# Mutation tests (must be caught by the formal equivalence proofs)
# ---------------------------------------------------------------------------

def _mutate(path, old, new):
    src = open(path, encoding="utf-8").read()
    assert src.count(old) == 1, (path, old)
    return src.replace(old, new)


@needs_sby_ghdl
def test_mutation_hbdechex_reset_char(tmp_path):
    mutant = tmp_path / "hbdechex.vhd"
    mutant.write_text(
        _mutate(equiv._vhd_path("hbdechex"), 'i_byte(6 downto 0) = "1010100"', 'i_byte(6 downto 0) = "1010101"'),
        encoding="utf-8",
    )
    r = equiv.check_leaf("hbdechex", vhdl_override=str(mutant), prove_timeout=30)
    assert not r["ok"]


@needs_sby_ghdl
def test_mutation_hbpack_drop_cmd_loaded_guard(tmp_path):
    mutant = tmp_path / "hbpack.vhd"
    mutant.write_text(
        _mutate(
            equiv._vhd_path("hbpack"),
            "if i_reset = '0' and i_stb = '1' and cmd_loaded = '1' and i_bits(4) = '1' then",
            "if i_reset = '0' and i_stb = '1' and i_bits(4) = '1' then",
        ),
        encoding="utf-8",
    )
    r = equiv.check_leaf("hbpack", vhdl_override=str(mutant), prove_timeout=30)
    assert not r["ok"]


@needs_sby_ghdl
def test_mutation_hbexecaxi_invert_inc(tmp_path):
    mutant = tmp_path / "hbexecaxi.vhd"
    mutant.write_text(
        _mutate(equiv._vhd_path("hbexecaxi"), "inc     <= not i_cmd_word(0);", "inc     <= i_cmd_word(0);"),
        encoding="utf-8",
    )
    r = equiv.check_leaf("hbexecaxi", vhdl_override=str(mutant), prove_timeout=30)
    assert not r["ok"]


@needs_sby_ghdl
def test_mutation_hbnewline_bad_lf(tmp_path):
    mutant = tmp_path / "hbnewline.vhd"
    mutant.write_text(
        _mutate(
            equiv._vhd_path("hbnewline"),
            'constant C_LF   : std_logic_vector(6 downto 0) := "0001010";',
            'constant C_LF   : std_logic_vector(6 downto 0) := "0001011";',
        ),
        encoding="utf-8",
    )
    r = equiv.check_leaf("hbnewline", vhdl_override=str(mutant), prove_timeout=30)
    assert not r["ok"]


@needs_sby_ghdl
def test_mutation_top_drop_ext_reset(tmp_path):
    mutant = tmp_path / "hexbus_axil_top.vhd"
    mutant.write_text(
        _mutate(equiv._vhd_path("hexbus_axil_top"), "w_reset   <= dec_reset or ext_reset;", "w_reset   <= dec_reset;"),
        encoding="utf-8",
    )
    r = equiv.check_top_compositional({}, vhdl_override=str(mutant))
    assert not r["ok"]


@needs_sby_ghdl
def test_mutation_pk_swap_valid_bits(tmp_path):
    mutant = tmp_path / "hexbus_axil_top_pk.vhd"
    mutant.write_text(
        _mutate(
            equiv._vhd_path("hexbus_axil_top_pk"),
            "                      & m_awvalid\n"
            "                      & m_wdata\n"
            "                      & m_wstrb\n"
            "                      & m_wvalid",
            "                      & m_wvalid\n"
            "                      & m_wdata\n"
            "                      & m_wstrb\n"
            "                      & m_awvalid",
        ),
        encoding="utf-8",
    )
    r = equiv.check_pk_compositional({}, vs_verilog=True, pk_vhdl_override=str(mutant))
    assert not r["ok"]


# ---------------------------------------------------------------------------
# Resource blow-up guard (PolarFire with MX4 = 2 LUTs, and Cyclone V)
# ---------------------------------------------------------------------------

@needs_plugin
@pytest.mark.parametrize(
    "mod",
    ["hbgenhex", "hbauto", "hbexecaxi", "rxuartlite", "txuartlite", "hexbus_axil_top", "hexbus_axil_top_pk"],
)
def test_resources_no_blowup(mod):
    r = equiv.check_synth(mod)
    errs = equiv.check_blowup(r)
    assert not errs, f"{mod} blow-up: {errs}\n{r}"


# ---------------------------------------------------------------------------
# Strict VHDL-93 analysis, elaboration, synthesis, and generic range checks
# ---------------------------------------------------------------------------

@needs_ghdl
def test_strict_vhdl93_analyze_and_elaborate(tmp_path):
    files = [v3._gate_path(m) for m in equiv.ALL_MODULES]
    r = subprocess.run(
        ["ghdl", "-a", "--std=93", "-Wall", f"--workdir={tmp_path}"] + files,
        capture_output=True,
        text=True,
    )
    assert r.returncode == 0 and not r.stderr.strip(), r.stderr

    for top in ("hexbus_axil_top", "hexbus_axil_top_pk"):
        r = subprocess.run(
            ["ghdl", "-e", "--std=93", f"--workdir={tmp_path}", top],
            cwd=tmp_path,
            capture_output=True,
            text=True,
        )
        assert r.returncode == 0 and not r.stderr.strip(), (top, r.stderr)


@needs_ghdl
@pytest.mark.parametrize(
    "top, generics",
    [
        ("hexbus_axil_top", []),
        ("hexbus_axil_top", ["-gCLK_FREQ_HZ=100000000", "-gBAUD_RATE=9600", "-gC_AXI_ADDR_WIDTH=16"]),
        ("hexbus_axil_top", ["-gCLK_FREQ_HZ=50000000", "-gBAUD_RATE=1000000", "-gC_AXI_ADDR_WIDTH=8"]),
        ("hexbus_axil_top_pk", []),
        ("hexbus_axil_top_pk", ["-gCLK_FREQ_HZ=100000000", "-gBAUD_RATE=9600", "-gC_AXI_ADDR_WIDTH=16"]),
    ],
)
def test_ghdl_synth_generics(tmp_path, top, generics):
    files = [v3._gate_path(m) for m in equiv.ALL_MODULES]
    subprocess.run(
        ["ghdl", "-a", "--std=93", f"--workdir={tmp_path}"] + files,
        check=True,
        capture_output=True,
        text=True,
    )
    r = subprocess.run(
        ["ghdl", "--synth", "--std=93", f"--workdir={tmp_path}"] + generics + [top],
        capture_output=True,
        text=True,
    )
    assert r.returncode == 0, (top, generics, r.stderr)


@needs_ghdl
@pytest.mark.parametrize(
    "top, generics",
    [
        ("hexbus_axil_top", ["-gC_AXI_ADDR_WIDTH=7"]),
        ("hexbus_axil_top", ["-gC_AXI_ADDR_WIDTH=33"]),
        ("hbexecaxi", ["-gADDRESS_WIDTH=31"]),
        ("hbauto", ["-gMAX_SCAN=0"]),
    ],
)
def test_ghdl_rejects_out_of_range_generics(tmp_path, top, generics):
    files = [v3._gate_path(m) for m in equiv.ALL_MODULES]
    subprocess.run(
        ["ghdl", "-a", "--std=93", f"--workdir={tmp_path}"] + files,
        check=True,
        capture_output=True,
        text=True,
    )
    r = subprocess.run(
        ["ghdl", "--synth", "--std=93", f"--workdir={tmp_path}"] + generics + [top],
        capture_output=True,
        text=True,
    )
    assert r.returncode != 0, f"Expected failure for {top} {generics}"


# ---------------------------------------------------------------------------
# V3 reset-refactor equivalence (quick sets, mutations, and resources)
# ---------------------------------------------------------------------------

@needs_sby_ghdl
@pytest.mark.parametrize(
    "name, mod, params, p_tmo, bmc_depths, quick_d",
    v3.QUICK_SETS,
    ids=[s[0] for s in v3.QUICK_SETS],
)
def test_v3_reset_equivalence_quick(name, mod, params, p_tmo, bmc_depths, quick_d):
    r = v3.check_v3_case(
        mod,
        params,
        prove_timeout=5 if quick_d is not None else p_tmo,
        bmc_depths=(quick_d,) if quick_d is not None else bmc_depths,
        force_bmc_depth=quick_d,
    )
    assert r["ok"], f"{name}: {r['status']} ({r['engine']})\n{r['log'][-2000:]}"


@needs_sby_ghdl
@pytest.mark.parametrize(
    "mid, mod, params, fname, old, new, depth",
    v3.MUTATIONS,
    ids=[m[0] for m in v3.MUTATIONS],
)
def test_v3_mutations_caught(tmp_path, mid, mod, params, fname, old, new, depth):
    orig = open(os.path.join(VHDL, fname), encoding="utf-8").read().replace("\r\n", "\n")
    mutant = tmp_path / fname
    mutant.write_text(v3._replace_exact(orig, old, new, mid), encoding="utf-8")
    r = v3.check_v3_case(
        mod,
        params,
        prove_timeout=60,
        bmc_timeout=60,
        vhdl_override=str(mutant),
        force_bmc_depth=depth if mod in v3.ALL_LEAVES else None,
    )
    assert (not r["ok"]) and (r["status"] == "FAILED"), (mid, r["status"], r["log"][-1000:])


@needs_plugin
@pytest.mark.parametrize(
    "mod",
    ["hbgenhex", "hbauto", "hbexecaxi", "rxuartlite", "txuartlite", "hexbus_axil_top", "hexbus_axil_top_pk"],
)
def test_v3_resources_no_blowup(mod):
    r = v3.check_synth_v3(mod)
    errs = equiv.check_blowup(r)
    for t in hdlproof.DEFAULT_TARGETS:
        v = r.get(f"gold_{t}", {})
        h = r.get(f"gate_{t}", {})
        for k in ("FF", "RAM"):
            if v.get(k, 0) != h.get(k, 0):
                errs.append(f"{t} {k}: {v.get(k, 0)} -> {h.get(k, 0)}")
    assert not errs, f"{mod} V3 resource error: {errs}\n{r}"
