"""Phase 1 tests for the unified IPDefinition architecture:
- sources.rebase_regspec
- filecheck / IPLibrary / Project round-trip with derived, checks, cores, blocks
- Project.definition_of(inst) per-instance elaboration (span, C header, export + GHDL)
- Composite IPs saved as new standalone IPs in an IP Library (linked & embedded, multi-core)
- UI lossless Save / Open round-trip through Library and Project (RegMapEditorPage + IPLibraryPage)
"""

import json
import os
import shutil
import subprocess

import pytest

from axil_studio.core import addrmap as A
from axil_studio.core import axilgen as G
from axil_studio.core import cheader
from axil_studio.core import export as E
from axil_studio.core import generators as GN
from axil_studio.core import ipwrap as W
from axil_studio.core import sources as SRC
from axil_studio.core.library import IPLibrary, LibEntry
from axil_studio.core.model import Project
from tests.conftest import ROOT

HAVE_GHDL = shutil.which("ghdl") is not None

MINI_CORE = """library ieee;
use ieee.std_logic_1164.all;

entity mini_core is
    generic (
        N_CH : positive range 1 to 8 := 2
    );
    port (
        clk    : in  std_logic;
        rst_n  : in  std_logic;
        i_duty : in  std_logic_vector(8*N_CH-1 downto 0);
        o_busy : out std_logic_vector(N_CH-1 downto 0)
    );
end entity mini_core;

architecture rtl of mini_core is
begin
    o_busy <= (others => '0');
end architecture rtl;
"""

AUX_CORE = """library ieee;
use ieee.std_logic_1164.all;

entity aux_core is
    port (
        clk    : in  std_logic;
        rst_n  : in  std_logic;
        i_ctrl : in  std_logic;
        o_stat : out std_logic
    );
end entity aux_core;

architecture rtl of aux_core is
begin
    o_stat <= i_ctrl;
end architecture rtl;
"""


def _mini_def(core_rel="rtl/mini_core.vhd"):
    return {
        "format": G.SPEC_FORMAT,
        "version": 1,
        "module": "mini_ip",
        "ip_version": "1.2.0",
        "desc": "Mini parameterized IP",
        "packed": True,
        "parameters": [
            {"name": "N_CH", "type": "int", "min": 1, "max": 8, "default": 2, "desc": "Channels"},
        ],
        "derived": [{"name": "HAS_CH", "expr": "N_CH > 0"}],
        "checks": [{"expr": "N_CH <= 8", "msg": "Max 8 channels"}],
        "registers": [
            {
                "name": "STAT",
                "offset": "0x00",
                "fields": [{"name": "BUSY", "lsb": 0, "width": "N_CH", "kind": "RO"}],
            },
            {
                "name": "CH{i}_DUTY",
                "offset": "0x10",
                "count": "N_CH",
                "stride": 4,
                "fields": [{"name": "VAL", "lsb": 0, "width": 8, "kind": "RW", "reset": 0}],
            },
        ],
        "core": {
            "entity": "mini_core",
            "sources": [core_rel],
            "if": "HAS_CH",
            "generics": {"N_CH": "N_CH"},
        },
        "pins": [],
        "connect": [
            {"from": "bus.aclk", "to": "core.clk"},
            {"from": "bus.aresetn", "to": "core.rst_n"},
            {"from": "core.o_busy", "to": "regs.i_stat_busy"},
            {"from": "regs.o_ch{i}_duty_val", "to": "core.i_duty[8*i+7:8*i]", "count": "N_CH"},
        ],
    }


def _ghdl_check(export_dir, tops):
    listed = (export_dir / E.FILELIST).read_text(encoding="utf-8").split()
    assert listed and all(f.endswith((".vhd", ".vhdl")) for f in listed), listed
    if not HAVE_GHDL:
        return
    work = export_dir / "work"
    work.mkdir()
    ar = subprocess.run(
        ["ghdl", "-a", "--std=93", "-Wall", f"--workdir={work}"] + [str(export_dir / f) for f in listed],
        capture_output=True, text=True,
    )
    assert ar.returncode == 0 and not ar.stderr.strip(), ar.stdout + ar.stderr
    for top in tops:
        er = subprocess.run(
            ["ghdl", "-e", "--std=93", f"--workdir={work}", top],
            cwd=work, capture_output=True, text=True,
        )
        assert er.returncode == 0 and not er.stderr.strip(), (top, er.stdout + er.stderr)


# ------------------------------------------------------------------ rebasing & validation
def test_rebase_regspec_handles_cores_blocks_and_nested_def(tmp_path):
    from_dir = str(tmp_path / "libs" / "sub")
    to_dir = str(tmp_path / "projects" / "app")
    d = {
        "core": {"entity": "c", "sources": ["rtl/c.vhd", "@studio/hdl/vhdl/common/skidbuffer.vhd"]},
        "cores": [{"name": "aux", "entity": "a", "sources": ["../shared/a.vhd"]}],
        "blocks": [
            {"name": "b1", "src": "blocks/b1.regspec.json"},
            {"name": "b2", "library": "../common.axlib.json", "ip": "crc"},
            {"name": "b3", "detached": True, "def": {"core": {"entity": "x", "sources": ["rtl/x.vhd"]}}},
        ],
    }
    out = SRC.rebase_regspec(d, from_dir, to_dir)
    assert out["core"]["sources"][0] == "../../libs/sub/rtl/c.vhd"
    assert out["core"]["sources"][1] == "@studio/hdl/vhdl/common/skidbuffer.vhd"
    assert out["cores"][0]["sources"][0] == "../../libs/shared/a.vhd"
    assert out["blocks"][0]["src"] == "../../libs/sub/blocks/b1.regspec.json"
    assert out["blocks"][1]["library"] == "../../libs/common.axlib.json"
    assert out["blocks"][2]["def"]["core"]["sources"][0] == "../../libs/sub/rtl/x.vhd"


def test_filecheck_library_and_project_roundtrip_axilgpio(tmp_path):
    gpio_dir = os.path.join(ROOT, "ips", "axilgpio", "core")
    raw = json.loads(open(os.path.join(gpio_dir, "axilgpio_regs.regspec.json"), encoding="utf-8").read())
    lib_dir = tmp_path / "libs"
    lib_dir.mkdir()
    rebased_for_lib = SRC.rebase_regspec(raw, gpio_dir, str(lib_dir))
    ip_for_lib = W.to_ipblock(rebased_for_lib, base_dir=str(lib_dir), name="axilgpio_d9")

    lib_path = lib_dir / "custom.axlib.json"
    lib = IPLibrary("Custom", str(lib_path))
    lib.put(LibEntry(ip_for_lib, rebased_for_lib))
    lib.save()

    reloaded_lib = IPLibrary.load(str(lib_path))
    entry = reloaded_lib.get("axilgpio_d9")
    assert entry is not None and W.is_ip_definition(entry.regspec)
    assert len(entry.ip.registers) == 8

    proj_dir = tmp_path / "proj" / "nested"
    proj_dir.mkdir(parents=True)
    proj_ip = entry.definition()
    proj_ip.regspec = SRC.rebase_regspec(proj_ip.regspec, str(lib_dir), str(proj_dir))
    p = Project("test_proj", [proj_ip], str(proj_dir / "p.axproj.json"),
                interconnect={"masters": [{"name": "cpu"}]})
    A.add_instance(p, "axilgpio_d9", "G0")
    A.readdress(p)
    p.save()

    p2 = Project.load(str(proj_dir / "p.axproj.json"))
    assert W.is_ip_definition(p2.get_ip("axilgpio_d9").regspec)
    assert len(p2.definition_of(p2.get_instance("G0")).registers) == 8


# ------------------------------------------------------------------ per-instance elaboration
def test_project_definition_of_elaborates_per_instance_and_exports(tmp_path):
    rtl = tmp_path / "rtl"
    rtl.mkdir()
    (rtl / "mini_core.vhd").write_text(MINI_CORE, encoding="utf-8")

    d = _mini_def("rtl/mini_core.vhd")
    ip = W.to_ipblock(d, base_dir=str(tmp_path), name="MINI")
    p = Project("inst_test", [ip], str(tmp_path / "p.axproj.json"),
                interconnect={"masters": [{"name": "cpu"}]})
    i_small = A.add_instance(p, "MINI", "M_SMALL")
    i_large = A.add_instance(p, "MINI", "M_LARGE")
    p.hdl_gen = {
        "blocks": {
            "M_SMALL": {"params": {"N_CH": 2}},
            "M_LARGE": {"params": {"N_CH": 6}},
        }
    }
    A.readdress(p)

    d_small = p.definition_of(i_small)
    d_large = p.definition_of(i_large)
    assert [r.name for r in d_small.registers] == ["STAT", "CH0_DUTY", "CH1_DUTY"]
    assert [r.name for r in d_large.registers] == ["STAT"] + [f"CH{i}_DUTY" for i in range(6)]
    assert d_large.span > d_small.span

    hdr = cheader.gen_system_header(p)
    assert "M_SMALL_CH1_DUTY" in hdr and "M_SMALL_CH2_DUTY" not in hdr
    assert "M_LARGE_CH5_DUTY" in hdr

    pl = E.plan(p, GN.discover()[0], str(tmp_path))
    assert not pl.errors, pl.errors
    out = tmp_path / "export"
    E.write(pl, str(out))
    _ghdl_check(out, ["m_small", "m_small_pk", "m_large", "m_large_pk", "axil_xbar", "axil_xbar_pk"])


# ------------------------------------------------------------------ composite IP in library
def test_composite_ip_with_library_linked_block_saved_to_library_and_exported(tmp_path):
    lib_dir = tmp_path / "libs"
    rtl_dir = lib_dir / "rtl"
    rtl_dir.mkdir(parents=True)
    (rtl_dir / "mini_core.vhd").write_text(MINI_CORE, encoding="utf-8")

    # 1. Base library IP
    base_lib_path = lib_dir / "base.axlib.json"
    base_lib = IPLibrary("BaseLib", str(base_lib_path))
    mini_d = _mini_def("rtl/mini_core.vhd")
    base_lib.put(LibEntry(W.to_ipblock(mini_d, base_dir=str(lib_dir), name="MINI"), mini_d))
    base_lib.save()

    # 2. Composite IP built in another folder, referencing BaseLib IP + parent param override + mirror
    comp_dir = tmp_path / "work" / "comp"
    comp_dir.mkdir(parents=True)
    entry = IPLibrary.load(str(base_lib_path)).get("MINI")
    blk_entry = W.block_from_entry(
        "m0", base_lib, entry, base_dir=str(comp_dir), base="0x100",
        values={"N_CH": "TOP_CH"}, embed=False,
    )
    comp_def = {
        "format": G.SPEC_FORMAT,
        "version": 1,
        "module": "COMP_TOP",
        "ip_version": "2.0.0",
        "desc": "Composite with library-linked block",
        "packed": True,
        "parameters": [{"name": "TOP_CH", "type": "int", "min": 1, "max": 8, "default": 3}],
        "registers": [
            {
                "name": "ID",
                "offset": "0x00",
                "fields": [{"name": "TAG", "lsb": 0, "width": 32, "kind": "CONST", "reset": "0xCAFE0001"}],
            },
            {
                "name": "SHADOW",
                "offset": "0x04",
                "fields": [{"name": "BUSY", "lsb": 0, "width": "TOP_CH", "kind": "RO", "mirror": "m0.STAT.BUSY"}],
            },
        ],
        "blocks": [blk_entry],
        "pins": [],
        "connect": [],
    }

    # 3. Save composite IP as a NEW standalone IP in a separate IP library
    comp_lib_dir = tmp_path / "shared_libs"
    comp_lib_dir.mkdir()
    comp_lib_path = comp_lib_dir / "composite.axlib.json"
    comp_lib = IPLibrary("CompositeLib", str(comp_lib_path))
    comp_for_lib = SRC.rebase_regspec(comp_def, str(comp_dir), str(comp_lib_dir))
    comp_ip = W.to_ipblock(comp_for_lib, base_dir=str(comp_lib_dir), name="COMP_TOP", source="CompositeLib")
    comp_lib.put(LibEntry(comp_ip, comp_for_lib))
    comp_lib.save()

    # 4. Reload library, import into project in a different directory, set TOP_CH=4, export + GHDL
    loaded_lib = IPLibrary.load(str(comp_lib_path))
    loaded_entry = loaded_lib.get("COMP_TOP")
    assert loaded_entry is not None and W.is_ip_definition(loaded_entry.regspec)
    assert loaded_entry.regspec["blocks"][0]["ip"] == "MINI"

    proj_dir = tmp_path / "projects" / "sys"
    proj_dir.mkdir(parents=True)
    proj_ip = loaded_entry.definition()
    proj_ip.regspec = SRC.rebase_regspec(proj_ip.regspec, str(comp_lib_dir), str(proj_dir))
    p = Project("comp_sys", [proj_ip], str(proj_dir / "sys.axproj.json"),
                interconnect={"masters": [{"name": "cpu"}]})
    inst = A.add_instance(p, "COMP_TOP", "COMP0")
    p.hdl_gen = {"blocks": {"COMP0": {"params": {"TOP_CH": 4}}}}
    A.readdress(p)

    reg_names = [r.name for r in p.definition_of(inst).registers]
    assert "M0_CH3_DUTY" in reg_names and "SHADOW" in reg_names

    pl = E.plan(p, GN.discover()[0], str(proj_dir))
    assert not pl.errors, pl.errors
    out = proj_dir / "hdl_out"
    E.write(pl, str(out))
    _ghdl_check(out, ["comp0", "comp0_pk", "axil_xbar", "axil_xbar_pk"])


def test_composite_multicore_and_embedded_block_in_library(tmp_path):
    rtl = tmp_path / "rtl"
    rtl.mkdir()
    (rtl / "mini_core.vhd").write_text(MINI_CORE, encoding="utf-8")
    (rtl / "aux_core.vhd").write_text(AUX_CORE, encoding="utf-8")

    base_lib = IPLibrary("InlineLib")
    mini_d = _mini_def(str(rtl / "mini_core.vhd"))
    base_entry = LibEntry(W.to_ipblock(mini_d, base_dir=str(tmp_path), name="MINI"), mini_d)
    blk = W.block_from_entry("m0", base_lib, base_entry, base_dir=str(tmp_path), base="0x100", embed=True)
    assert blk["detached"] and "def" in blk

    multi_def = {
        "format": G.SPEC_FORMAT,
        "version": 1,
        "module": "MULTI_IP",
        "ip_version": "1.0.0",
        "packed": True,
        "registers": [
            {
                "name": "AUX",
                "offset": "0x00",
                "fields": [
                    {"name": "CTRL", "lsb": 0, "width": 1, "kind": "RW", "reset": 0},
                    {"name": "STAT", "lsb": 1, "width": 1, "kind": "RO"},
                ],
            }
        ],
        "cores": [
            {"name": "aux", "entity": "aux_core", "sources": ["rtl/aux_core.vhd"], "generics": {}},
        ],
        "blocks": [blk],
        "pins": [],
        "connect": [
            {"from": "bus.aclk", "to": "core.aux.clk"},
            {"from": "bus.aresetn", "to": "core.aux.rst_n"},
            {"from": "regs.o_aux_ctrl", "to": "core.aux.i_ctrl"},
            {"from": "core.aux.o_stat", "to": "regs.i_aux_stat"},
        ],
    }

    lib_dir = tmp_path / "pkg_lib"
    lib_dir.mkdir()
    lib_path = lib_dir / "multi.axlib.json"
    lib = IPLibrary("MultiLib", str(lib_path))
    rebased = SRC.rebase_regspec(multi_def, str(tmp_path), str(lib_dir))
    lib.put(LibEntry(W.to_ipblock(rebased, base_dir=str(lib_dir), name="MULTI_IP"), rebased))
    lib.save()

    loaded = IPLibrary.load(str(lib_path)).get("MULTI_IP")
    proj_dir = tmp_path / "app_proj"
    proj_dir.mkdir()
    ip = loaded.definition()
    ip.regspec = SRC.rebase_regspec(ip.regspec, str(lib_dir), str(proj_dir))
    p = Project("multi_proj", [ip], str(proj_dir / "m.axproj.json"),
                interconnect={"masters": [{"name": "cpu"}]})
    A.add_instance(p, "MULTI_IP", "U_MULTI")
    A.readdress(p)

    pl = E.plan(p, GN.discover()[0], str(proj_dir))
    assert not pl.errors, pl.errors
    out = proj_dir / "out"
    E.write(pl, str(out))
    _ghdl_check(out, ["u_multi", "u_multi_pk", "axil_xbar", "axil_xbar_pk"])


# ------------------------------------------------------------------ UI lossless round-trip
def test_ui_lossless_save_and_open_library_and_project(qapp, no_dialogs, tmp_path):
    from axil_studio.project import ProjectContext
    from axil_studio.tools.ip_library import IPLibraryPage
    from axil_studio.tools.regmap import RegMapEditorPage

    rtl = tmp_path / "rtl"
    rtl.mkdir()
    core_path = rtl / "aux_core.vhd"
    core_path.write_text(AUX_CORE, encoding="utf-8")

    proj_dir = tmp_path / "proj"
    proj_dir.mkdir()
    lib_dir = tmp_path / "libs"
    lib_dir.mkdir()

    ctx = ProjectContext(qapp)
    ctx.new("RoundTrip")
    ctx.save(str(proj_dir / "rt.axproj.json"))
    lib = ctx.new_library(str(lib_dir / "rt.axlib.json"), "RTLib")

    regmap = RegMapEditorPage(ctx)
    lib_page = IPLibraryPage(ctx)
    try:
        # 1. Start new IP from VHDL core and assign a register port
        from axil_studio.tools import ip_editor as IE
        regmap.new_ip()
        regmap._set_name("AUX_IP")
        regmap.ip_steps.source_step.add_path(str(core_path))
        regmap.ip_steps.iface_step.set_role("core.i_ctrl", IE.ROLE_REG)
        regmap._place([0], None)
        assert regmap.template is not None and regmap.template["core"]["entity"] == "aux_core"

        # 2. Save to IP Library -> must preserve full IPDefinition (core, connect, pins, etc.)
        assert regmap._save_library(lib, "1.1.0")
        stored = lib.get("AUX_IP", "1.1.0")
        assert stored is not None and W.is_ip_definition(stored.regspec)
        assert stored.regspec["core"]["entity"] == "aux_core"

        # 3. Re-open from IP Library -> must restore template mode (not strip to plain spec!)
        regmap.new_spec()
        assert regmap.template is not None and "core" not in regmap.template
        lib_page._sel = ("lib", lib, stored)
        regmap.load_spec(
            None,
            "1.1.0 from RTLib",
            lib.name,
            template=stored.regspec,
            base_dir=str(lib_dir),
        )
        assert regmap.template is not None and regmap.template["core"]["entity"] == "aux_core"
        assert regmap.ip_steps.inst.ok, regmap.ip_steps.inst.errors

        # 4. Save to Project -> must keep full IPDefinition on Project IP
        assert regmap._save_project("AUX_IP", ask=False)
        proj_ip = ctx.project.get_ip("AUX_IP")
        assert proj_ip is not None and W.is_ip_definition(proj_ip.regspec)

        # 5. Re-open from Project -> must keep template mode active
        regmap.new_spec()
        assert regmap.template is not None and "core" not in regmap.template
        assert regmap.edit_project_ip("AUX_IP")
        assert regmap.template is not None and regmap.template["core"]["entity"] == "aux_core"
        assert regmap.ip_steps.inst.ok, regmap.ip_steps.inst.errors
    finally:
        lib_page.close()
        regmap.close()


def test_phase2_add_block_from_library_and_detach(qapp, no_dialogs, tmp_path):
    from axil_studio.core import axilgen as G
    from axil_studio.project import ProjectContext
    from axil_studio.tools.regmap import RegMapEditorPage

    proj_dir = tmp_path / "proj"
    proj_dir.mkdir()
    lib_dir = tmp_path / "libs"
    lib_dir.mkdir()
    ctx = ProjectContext(qapp)
    ctx.new("CompLibUI")
    ctx.save(str(proj_dir / "comp_ui.axproj.json"))
    lib = ctx.new_library(str(lib_dir / "std.axlib.json"), "StdLib")

    blk_spec = G.ModuleSpec("CRC", "", [
        G.RegSpec("CTRL", 0, fields=[G.FieldSpec("INIT", 0, 1, "PULSE")]),
        G.RegSpec("DATA", 4, fields=[G.FieldSpec("WORD", 0, 32, "RW")]),
    ])
    blk_ip = G.to_ipblock(blk_spec, 0, with_spec=True)
    ctx.store_in_library(lib, blk_ip, blk_spec.to_dict(), source_dir=str(lib_dir))
    entry = lib.get("CRC", blk_ip.version)
    assert entry is not None

    regmap = RegMapEditorPage(ctx)
    try:
        regmap.new_spec()
        regmap._set_name("HUB")
        regmap.add_block_from_library(lib, entry, name="crc_link", embed=False)
        regmap.add_block_from_library(lib, entry, name="crc_emb", embed=True)

        names = [b["name"] for b in regmap._layout]
        assert names == ["crc_link", "crc_emb"]
        assert "CRC_LINK_CTRL" in [r.name for r in regmap.spec.registers]
        assert "CRC_EMB_DATA" in [r.name for r in regmap.spec.registers]

        regmap._refresh_regs("b:crc_link")
        assert "std.axlib.json" in regmap.blk_state.text()

        # Detach then re-attach linked block
        regmap.toggle_detach(ask=False)
        bdict = regmap._block_entry("crc_link")
        assert bdict.get("detached") is True
        regmap._refresh_regs("b:crc_link")
        regmap.toggle_detach(ask=False)
        assert not bdict.get("detached")

        # Save composite IP as standalone entry in library & verify GHDL elaboration
        assert regmap._save_library(lib, "1.0.0")
        saved_hub = lib.get("HUB", "1.0.0")
        assert saved_hub is not None and W.is_ip_definition(saved_hub.regspec)
        inst = W.build(saved_hub.regspec, {}, "hub0", str(lib_dir))
        assert inst.ok, inst.errors
        if HAVE_GHDL:
            work = tmp_path / "work_hub"
            work.mkdir()
            f1 = tmp_path / "hub0_regs.vhd"
            f2 = tmp_path / "hub0.vhd"
            f1.write_text(inst.regs_vhdl, encoding="utf-8")
            f2.write_text(inst.top_vhdl, encoding="utf-8")
            skid = os.path.join(ROOT, "hdl", "vhdl", "common", "skidbuffer.vhd")
            ar = subprocess.run(["ghdl", "-a", "--std=93", "-Wall", f"--workdir={work}", skid, str(f1), str(f2)],
                                capture_output=True, text=True)
            assert ar.returncode == 0 and not ar.stderr.strip(), ar.stdout + ar.stderr
            er = subprocess.run(["ghdl", "-e", "--std=93", f"--workdir={work}", inst.top_name],
                                cwd=work, capture_output=True, text=True)
            assert er.returncode == 0 and not er.stderr.strip(), er.stdout + er.stderr
    finally:
        regmap.close()


def test_phase2_multicore_source_and_interface_ui(qapp, no_dialogs, tmp_path):
    from axil_studio.project import ProjectContext
    from axil_studio.tools import ip_editor as IE
    from axil_studio.tools.regmap import RegMapEditorPage

    rtl = tmp_path / "rtl"
    rtl.mkdir()
    c1 = rtl / "mini_core.vhd"
    c2 = rtl / "aux_core.vhd"
    c1.write_text(MINI_CORE, encoding="utf-8")
    c2.write_text(AUX_CORE, encoding="utf-8")

    ctx = ProjectContext(qapp)
    ctx.new("MultiUI")
    regmap = RegMapEditorPage(ctx)
    try:
        regmap.new_ip()
        regmap._set_name("MULTI_IP")
        src = regmap.ip_steps.source_step
        iface = regmap.ip_steps.iface_step

        src.add_path(str(c1))
        lbl = src.add_extra_core(str(c2), name="aux")
        assert lbl == "aux"
        assert len(regmap.template.get("cores", [])) == 1

        # Second user core ports must be editable (not treated as imported block)
        info = iface._infos.get("core.aux.i_ctrl")
        assert info is not None and info["block"] == ""
        iface.set_role("core.aux.i_ctrl", IE.ROLE_REG)
        regmap._place([0], None)

        inst = regmap.ip_steps.inst
        assert inst is not None and inst.ok, inst.errors
        if HAVE_GHDL:
            work = tmp_path / "work_multi"
            work.mkdir()
            f_regs = tmp_path / "ip0_regs.vhd"
            f_top = tmp_path / "ip0.vhd"
            f_regs.write_text(inst.regs_vhdl, encoding="utf-8")
            f_top.write_text(inst.top_vhdl, encoding="utf-8")
            skid = os.path.join(ROOT, "hdl", "vhdl", "common", "skidbuffer.vhd")
            ar = subprocess.run(
                ["ghdl", "-a", "--std=93", "-Wall", f"--workdir={work}",
                 skid, str(c1), str(c2), str(f_regs), str(f_top)],
                capture_output=True, text=True,
            )
            assert ar.returncode == 0 and not ar.stderr.strip(), ar.stdout + ar.stderr
            er = subprocess.run(["ghdl", "-e", "--std=93", f"--workdir={work}", "ip0"],
                                cwd=work, capture_output=True, text=True)
            assert er.returncode == 0 and not er.stderr.strip(), er.stdout + er.stderr

        # Removing the extra core cleans its links cleanly
        src.remove_extra_core(0)
        assert "cores" not in regmap.template
    finally:
        regmap.close()


def test_phase2_live_param_preview_and_formula_editing(qapp, no_dialogs, tmp_path, monkeypatch):
    from axil_studio.dialogs import FieldDialog, RegDialog
    from axil_studio.project import ProjectContext
    from axil_studio.tools.regmap import RegMapEditorPage

    ctx = ProjectContext(qapp)
    ctx.new("FormulaUI")
    regmap = RegMapEditorPage(ctx)
    try:
        d = {
            "format": "axil-regspec",
            "version": 1,
            "module": "FLEX_IP",
            "generate": "regs",
            "parameters": [
                {"name": "N_CH", "type": "int", "min": 1, "max": 8, "default": 2, "desc": "Channels"},
                {"name": "DATA_W", "type": "int", "min": 4, "max": 16, "default": 8, "desc": "Width"},
                {"name": "HAS_OPT", "type": "bool", "default": True, "desc": "Optional reg"},
            ],
            "registers": [
                {
                    "name": "CH_{i}",
                    "offset": "0x00",
                    "count": "N_CH",
                    "stride": "0x04",
                    "fields": [
                        {"name": "VAL", "lsb": 0, "width": "DATA_W", "kind": "RW", "reset": 0, "desc": "Sample"},
                    ],
                },
            ],
        }
        regmap.load_spec(None, "Formula test", template=d, base_dir=str(tmp_path))
        assert regmap.fixed_hdl == ""
        assert not regmap.param_bar.isHidden()
        assert regmap.add_reg_btn.isEnabled()
        assert [r.name for r in regmap.spec.registers] == ["CH_0", "CH_1"]
        assert regmap.spec.registers[0].fields[0].width == 8

        # Live preview update expands array & field width
        regmap._param_bar_edited("N_CH", "4")
        regmap._param_bar_edited("DATA_W", "12")
        assert [r.name for r in regmap.spec.registers] == ["CH_0", "CH_1", "CH_2", "CH_3"]
        assert regmap.spec.registers[0].fields[0].width == 12

        # Add parameterized conditional register + formula field via mocked dialogs
        monkeypatch.setattr(RegDialog, "ask_template", classmethod(lambda cls, *a, **kw: {
            "name": "OPT_REG", "offset": "0x20", "if": "HAS_OPT", "desc": "Opt",
        }))
        monkeypatch.setattr(FieldDialog, "ask_template", classmethod(lambda cls, *a, **kw: {
            "name": "BUS_W", "lsb": 0, "width": "DATA_W", "kind": "RW", "reset": 0, "desc": "Opt field",
        }))
        regmap.add_reg()
        assert any(r.name == "OPT_REG" for r in regmap.spec.registers)
        opt = next(r for r in regmap.spec.registers if r.name == "OPT_REG")
        assert opt.fields[0].width == 12

        # Turning HAS_OPT off in live preview hides OPT_REG dynamically
        regmap._param_bar_edited("HAS_OPT", False)
        assert not any(r.name == "OPT_REG" for r in regmap.spec.registers)
    finally:
        regmap.close()


def test_regmap_ui_geometry_stability(qapp, no_dialogs):
    """Clicking registers, ports, steps and unplaced signals must not jump heights, column widths, or pane widths."""
    from axil_studio.project import ProjectContext
    from axil_studio.tools import ip_editor as IE
    from axil_studio.tools.regmap import RegMapEditorPage

    ctx = ProjectContext(qapp)
    ctx.project = Project.load(os.path.join(ROOT, "examples", "cmd_seq_rs485", "rs485_terminal.axproj.json"))
    page = RegMapEditorPage(ctx)
    try:
        page.resize(1280, 820)
        page.show()
        qapp.processEvents()

        assert page.minimumSizeHint().height() <= 640
        assert page.minimumSizeHint().width() <= 960
        base_bm_y = page.bitmap.y()
        base_fld_y = page.fields.y()
        base_left_w = page.reg_tree.width()
        base_cols = [page.fields.columnWidth(c) for c in range(7)]

        for r in page.spec.registers[:6]:
            page._refresh_regs(r.name)
            qapp.processEvents()
            assert page.bitmap.y() == base_bm_y
            assert page.fields.y() == base_fld_y
            assert page.reg_tree.width() == base_left_w
            assert [page.fields.columnWidth(c) for c in range(7)] == base_cols

        gpio_path = os.path.join(ROOT, "ips", "axilgpio", "core", "axilgpio_regs.regspec.json")
        raw = json.loads(open(gpio_path, encoding="utf-8").read())
        page.load_spec(None, "gpio", template=raw, base_dir=os.path.dirname(gpio_path))
        for st in range(4):
            page.ip_steps.go(st)
            qapp.processEvents()
            assert page.minimumSizeHint().height() <= 640
            assert page.minimumSizeHint().width() <= 960

        it = page.ip_steps.iface_step
        page.ip_steps.go(IE.STEP_IFACE)
        qapp.processEvents()
        insp_h = it.inspector.height()
        for k in list(it._infos)[:6]:
            it.select(k)
            qapp.processEvents()
            assert it.inspector.height() == insp_h
            assert page.minimumSizeHint().height() <= 640

        page.ip_steps.go(IE.STEP_REGS)
        page.spec.unplaced.append(G.FieldSpec("VERY_LONG_UNPLACED_SIGNAL_NAME", 0, 16, "RW", 0, "desc"))
        page._refresh_unplaced()
        qapp.processEvents()
        left_w_before = page.reg_tree.width()
        page.unplaced.topLevelItem(0).setSelected(True)
        qapp.processEvents()
        assert page.reg_tree.width() == left_w_before
        assert page.place_btn.parentWidget().minimumSizeHint().width() <= 460
    finally:
        page.close()
