"""cmd_seq VHDL-93 sources (hdl/vhdl/cmd_seq): 1:1 translation of hdl/cmd_seq/rtl/*.v
(roadmap step 3.4, part 1).

1. Formal equivalence (V1): proven cycle by cycle equal to the Verilog original
   (cmd_seq_core directly, cmd_seq and cmd_seq_axi4 compositionally across cut-point
   boundaries with initial values checked).
2. Mutation checks: verifies that bugs inside cmd_seq_core, in generic propagation
   to u_core, or in dmem write-port priority are caught.
3. Resources (PolarFire via synth_microchip, Cyclone V via synth_intel_alm):
   reports LUT / FF / CARRY / RAM counts and guards against a gross >1.5x blow-up.
4. Strict VHDL-93: GHDL analyses (--std=93 -Wall), elaborates, and synthesizes all
   three entities across default and non-default generics.
"""

import importlib.util
import os
import shutil
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VHDL = os.path.join(ROOT, "hdl", "vhdl", "cmd_seq")
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import hdlproof  # noqa: E402

_spec = importlib.util.spec_from_file_location("cmdseq_equiv", os.path.join(VHDL, "verif", "equiv_cmdseq.py"))
equiv = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(equiv)

ORDER = ["cmd_seq_core.vhd", "cmd_seq.vhd", "cmd_seq_axi4.vhd"]

needs_plugin = pytest.mark.skipif(
    not hdlproof.have_ghdl_plugin(),
    reason="Yosys with the GHDL plugin (yosys -m ghdl) not installed",
)

# Not a tolerance on small differences, only a stop for a gross increase
BLOWUP = 1.5


@needs_plugin
@pytest.mark.parametrize("i", range(len(equiv.QUICK_SETS)), ids=[s[0] for s in equiv.QUICK_SETS])
def test_vhdl_is_equivalent_to_verilog(i):
    _, top, params = equiv.QUICK_SETS[i]
    r = equiv.check(top, params, synth=True)
    assert r["ok"], f"{r['proven']} proven, {r['unproven']} unproven, initial values {r['inits']}\n" + r["log"][-3000:]
    assert not r["inits"], f"initial values differ: {r['inits']}"
    for t in hdlproof.DEFAULT_TARGETS:
        v, h = r["gold_" + t], r["gate_" + t]
        assert v and h, (t, "no synthesis report", v, h)
        for k in ("LUT", "FF", "CARRY", "RAM"):
            if t == "polarfire" and k == "LUT":
                # Yosys maps Verilog R[0..15] muxes to MX4 and GHDL's to CFG4, while
                # hdlproof._stat only sums CFG\d into LUT; each MX4 replaces ~2 CFG4s.
                gv = v.get("LUT", 0) + 2 * v.get("MX4", 0)
                hv = h.get("LUT", 0) + 2 * h.get("MX4", 0)
                assert hv <= gv * BLOWUP + 4, (t, "LUT+2*MX4", "resource blow-up", v, h)
            else:
                assert h.get(k, 0) <= v.get(k, 0) * BLOWUP + 4, (t, k, "resource blow-up", v, h)


@needs_plugin
def test_compositional_check_catches_mutations(tmp_path):
    """Compositional split must catch core bugs, generic-map bugs, and wrapper memory bugs."""
    for f in ORDER:
        shutil.copy(os.path.join(VHDL, f), tmp_path / f)

    core_orig = (tmp_path / "cmd_seq_core.vhd").read_text(encoding="utf-8")
    seq_orig = (tmp_path / "cmd_seq.vhd").read_text(encoding="utf-8")

    params_small = {
        "SELF_ID": hdlproof.U(0x10, 8),
        "IMEM_AW": hdlproof.N(3),
        "DMEM_AW": hdlproof.N(2),
        "PT_TIMEOUT": hdlproof.N(4),
        "BUS_TIMEOUT": hdlproof.N(4),
    }

    # Mutation A: wrong ALU addition inside cmd_seq_core
    bad_add_old = "alu_res <= std_logic_vector(f_sum(31 downto 0));"
    bad_add_new = "alu_res <= std_logic_vector(f_sum(31 downto 0) + 1);"
    assert core_orig.count(bad_add_old) == 1
    (tmp_path / "cmd_seq_core.vhd").write_text(core_orig.replace(bad_add_old, bad_add_new, 1), encoding="utf-8")
    r_a = equiv.check("cmd_seq", params_small, synth=False, vhdl_dir=str(tmp_path))
    assert not r_a["ok"] and r_a["unproven"] != 0, "Mutation A (core ALU) was not caught"
    (tmp_path / "cmd_seq_core.vhd").write_text(core_orig, encoding="utf-8")

    # Mutation B: broken generic propagation from cmd_seq to u_core
    bad_gen_old = "SELF_ID     => SELF_ID,"
    bad_gen_new = 'SELF_ID     => x"00",'
    assert seq_orig.count(bad_gen_old) == 1
    (tmp_path / "cmd_seq.vhd").write_text(seq_orig.replace(bad_gen_old, bad_gen_new, 1), encoding="utf-8")
    r_b = equiv.check("cmd_seq", params_small, synth=False, vhdl_dir=str(tmp_path))
    assert not r_b["ok"] and r_b["unproven"] != 0, "Mutation B (generic map) was not caught"

    # Mutation C: wrong dmem write-port priority (Port A before Port B)
    dmem_old = (
        "            if b_we = '1' then\n"
        "                dmem(to_integer(unsigned(b_addr))) <= b_wdata;\n"
        "            else\n"
        "                b_rdata <= dmem(to_integer(unsigned(b_addr)));\n"
        "            end if;\n\n"
        "            if core_d_we = '1' then\n"
        "                dmem(to_integer(unsigned(a_addr))) <= core_d_wdata;\n"
        "            end if;\n"
        "            core_d_rdata <= dmem(to_integer(unsigned(a_addr)));"
    )
    dmem_new = (
        "            if core_d_we = '1' then\n"
        "                dmem(to_integer(unsigned(a_addr))) <= core_d_wdata;\n"
        "            end if;\n"
        "            core_d_rdata <= dmem(to_integer(unsigned(a_addr)));\n\n"
        "            if b_we = '1' then\n"
        "                dmem(to_integer(unsigned(b_addr))) <= b_wdata;\n"
        "            else\n"
        "                b_rdata <= dmem(to_integer(unsigned(b_addr)));\n"
        "            end if;"
    )
    assert seq_orig.count(dmem_old) == 1
    (tmp_path / "cmd_seq.vhd").write_text(seq_orig.replace(dmem_old, dmem_new, 1), encoding="utf-8")
    r_c = equiv.check("cmd_seq", params_small, synth=False, vhdl_dir=str(tmp_path))
    assert not r_c["ok"] and r_c["unproven"] != 0, "Mutation C (dmem priority) was not caught"


@pytest.mark.skipif(not shutil.which("ghdl"), reason="ghdl not installed")
def test_sources_are_strict_vhdl93(tmp_path):
    for f in ORDER:
        shutil.copy(os.path.join(VHDL, f), tmp_path / f)

    r = subprocess.run(
        ["ghdl", "-a", "--std=93", "-Wall"] + ORDER,
        cwd=tmp_path,
        capture_output=True,
        text=True,
    )
    assert r.returncode == 0 and not r.stderr.strip(), r.stderr

    for top in ("cmd_seq_core", "cmd_seq", "cmd_seq_axi4"):
        r = subprocess.run(
            ["ghdl", "-e", "--std=93", top],
            cwd=tmp_path,
            capture_output=True,
            text=True,
        )
        assert r.returncode == 0, (top, r.stderr)

    synth_cases = [
        ("cmd_seq_core", []),
        ("cmd_seq_core", ["-gSELF_ID=10100101", "-gIMEM_AW=16", "-gDMEM_AW=13", "-gBUS_TIMEOUT=0"]),
        ("cmd_seq", []),
        ("cmd_seq", [
            "-gSELF_ID=00010000", "-gADDR_CHECK=true", "-gSELF_HI=10000011",
            "-gFWD_BASE=10000011000000000000000000000000",
            "-gFWD_MASK=11111111000000000000000000000000",
            "-gIMEM_AW=4", "-gDMEM_AW=3", "-gPT_TIMEOUT=1", "-gBUS_TIMEOUT=0",
        ]),
        ("cmd_seq_axi4", [
            "-gADDR_CHECK=true", "-gIMEM_AW=3", "-gDMEM_AW=2",
            "-gS_ID_WIDTH=8", "-gM_ID_WIDTH=4",
        ]),
    ]
    for top, generics in synth_cases:
        r = subprocess.run(
            ["ghdl", "--synth", "--std=93"] + generics + [top],
            cwd=tmp_path,
            capture_output=True,
            text=True,
        )
        assert r.returncode == 0, (top, generics, r.stderr)
