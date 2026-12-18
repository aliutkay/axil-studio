"""HDL export (core/export.py) and IP source files (core/sources.py)."""

import json
import os
import shutil
import subprocess

import pytest

from axil_studio.core import export as E
from axil_studio.core import generators as GN
from axil_studio.core import sources as SRC
from axil_studio.core.library import IPLibrary, LibEntry
from axil_studio.core.model import Project
from tests.conftest import ROOT

EX = os.path.join(ROOT, "examples")
RS485 = os.path.join(EX, "cmd_seq_rs485", "rs485_terminal.axproj.json")


def _gens():
    return GN.discover()[0]


def _plan(path):
    return E.plan(Project.load(path), _gens(), os.path.dirname(path))


def test_every_project_ip_lists_existing_sources():
    for lib in ("ips/axilgpio/axilgpio.axlib.json", "ips/uart/uart.axlib.json"):
        path = os.path.join(ROOT, lib)
        for e in IPLibrary.load(path).entries:
            assert e.ip.sources, e.name
            for s in e.ip.sources:
                assert os.path.isfile(SRC.resolve(s, os.path.dirname(path))), s
    for g in _gens().values():
        assert g.sources and all(os.path.isfile(s) for s in g.sources), g.id


def test_paths_follow_their_file(tmp_path):
    ext = tmp_path / "lib" / "rtl" / "core.vhd"
    ext.parent.mkdir(parents=True)
    ext.write_text("-- core\n")
    lib_dir, proj_dir = str(tmp_path / "lib"), str(tmp_path / "work" / "proj")
    entries = ["rtl/core.vhd", "@studio/hdl/v2005/common/skidbuffer.v"]
    moved = SRC.rebase(entries, lib_dir, proj_dir)
    assert moved == ["../../lib/rtl/core.vhd", "@studio/hdl/v2005/common/skidbuffer.v"]
    assert SRC.resolve(moved[0], proj_dir) == str(ext)
    assert SRC.relative(os.path.join(ROOT, "hdl", "easyaxil.v"), proj_dir) == "@studio/hdl/easyaxil.v"
    assert SRC.rebase(["a.v"], "", proj_dir) == ["a.v"]       # nothing to re-base against


def test_library_import_and_save_as_rebase_sources(qapp, tmp_path):
    from axil_studio.project import ProjectContext
    (tmp_path / "lib" / "rtl").mkdir(parents=True)
    (tmp_path / "lib" / "rtl" / "my_core.v").write_text("module my_core; endmodule\n")
    lib = IPLibrary("L", str(tmp_path / "lib" / "my.axlib.json"))
    import copy
    src = copy.deepcopy(Project.load(RS485).get_ip("axilgpio"))
    src.name, src.sources = "MYIP", ["rtl/my_core.v"]
    lib.put(LibEntry(src))
    lib.save()
    ctx = ProjectContext(qapp)
    (tmp_path / "a").mkdir()
    ctx.save(str(tmp_path / "a" / "p.axproj.json"))
    ctx.import_from_library(IPLibrary.load(lib.path), IPLibrary.load(lib.path).entries[0])
    assert ctx.project.get_ip("MYIP").sources == ["../lib/rtl/my_core.v"]
    (tmp_path / "b" / "c").mkdir(parents=True)
    ctx.save(str(tmp_path / "b" / "c" / "p.axproj.json"))
    assert ctx.project.get_ip("MYIP").sources == ["../../lib/rtl/my_core.v"]
    again = Project.load(str(tmp_path / "b" / "c" / "p.axproj.json"))
    assert SRC.resolve(again.get_ip("MYIP").sources[0], str(tmp_path / "b" / "c")) == str(tmp_path / "lib" / "rtl" / "my_core.v")


def test_one_copy_of_every_file_and_compile_order():
    pl = _plan(RS485)
    assert not pl.errors
    names = [i.name for i in pl.items]
    assert len(names) == len(set(names))                     # no file twice
    assert pl.groups == ["common", "axilgpio", "uart", "hexbus", "interconnect", "cmd_seq"]
    shared = {i.name for i in pl.in_group("common")}
    # skidbuffer.vhd: GPIO, UART and axilxbar; reset_bridge.vhd: shared reset sync for VHDL
    assert shared == {"skidbuffer.vhd", "reset_bridge.vhd"}
    uart = [i.name for i in pl.in_group("uart")]
    assert uart.index("axiluart_phy.vhd") < uart.index("uart1_pk.vhd")   # sources before the blocks
    assert not any(n.endswith(("_inst.v", "_tb.v", "_inst.vhd", "_tb.vhd", ".md", ".json")) for n in names)
    # 100% VHDL export: zero Verilog files anywhere
    assert not any(i.name.endswith((".v", ".sv")) for i in pl.items)
    hb_names = {i.name for i in pl.in_group("hexbus")}
    assert {"hexbus_axil_top.vhd", "hexbus_axil_top_pk.vhd", "hexbus_pk.vhd", "hexbus_axi.vhd"} <= hb_names
    cs_names = {i.name for i in pl.in_group("cmd_seq")}
    assert cs_names == {
        "cmd_seq_core.vhd", "cmd_seq.vhd",
        "seq_main_cmd_seq_pk.vhd", "seq_gpio_cmd_seq_pk.vhd", "seq_uart_cmd_seq_pk.vhd",
    }


def test_conflicting_files_stop_the_export(tmp_path):
    p = Project.load(RS485)
    other = tmp_path / "skidbuffer.vhd"
    other.write_text("-- other skidbuffer\n")
    p.get_ip("axilgpio").sources = p.get_ip("axilgpio").sources + [str(other)]
    pl = E.plan(p, _gens(), os.path.dirname(RS485))
    assert any("skidbuffer.vhd" in e for e in pl.errors)
    with pytest.raises(E.ExportError):
        E.write(pl, str(tmp_path / "out"))
    assert not (tmp_path / "out").exists()
    # stem clash: Verilog skidbuffer.v alongside VHDL skidbuffer.vhd must also be refused
    v_skid = tmp_path / "skidbuffer.v"
    v_skid.write_text("module skidbuffer; endmodule\n")
    p.get_ip("axilgpio").sources[-1] = str(v_skid)
    pl_clash = E.plan(p, _gens(), os.path.dirname(RS485))
    assert any("skidbuffer" in e for e in pl_clash.errors)
    # the same file reached through another path is not a conflict: one copy
    same = tmp_path / "copy" / "skidbuffer.vhd"
    same.parent.mkdir()
    shutil.copy(os.path.join(ROOT, "hdl", "vhdl", "common", "skidbuffer.vhd"), same)
    p.get_ip("axilgpio").sources[-1] = str(same)
    assert not E.plan(p, _gens(), os.path.dirname(RS485)).errors


def test_missing_source_is_an_error():
    p = Project.load(RS485)
    p.get_ip("axilgpio").sources.append("nowhere/gone.vhd")
    assert any("gone.vhd" in e for e in E.plan(p, _gens(), os.path.dirname(RS485)).errors)


def test_write_keeps_unchanged_files_and_cleans_up_only_its_own(tmp_path):
    out = str(tmp_path / "x")
    p = Project.load(RS485)
    pl = E.plan(p, _gens(), os.path.dirname(RS485))
    res = E.write(pl, out)
    assert len(res["written"]) == len(pl.items) and not res["unchanged"]
    m = json.loads((tmp_path / "x" / E.MANIFEST).read_text())
    assert [f["path"] for f in m["files"]] == [i.rel for i in pl.items]
    (tmp_path / "x" / "ip" / "notes.txt").write_text("mine")        # a user file: never touched
    stamp = os.path.getmtime(os.path.join(out, "ip", "axilgpio", "axilgpio.vhd"))
    res = E.write(pl, out)
    assert not res["written"] and len(res["unchanged"]) == len(pl.items)
    assert os.path.getmtime(os.path.join(out, "ip", "axilgpio", "axilgpio.vhd")) == stamp
    # the GPIO goes: its files are removed, one changed by hand stays
    (tmp_path / "x" / "ip" / "axilgpio" / "gpio_pk.vhd").write_text("-- edited\n")
    for inst in [i for i, _ in p.walk() if i.ip == "axilgpio"]:
        inst.ip = ""                                      # an external slave now
    res = E.write(E.plan(p, _gens(), os.path.dirname(RS485)), out)
    assert "ip/axilgpio/axilgpio.vhd" in res["removed"] and res["kept"] == ["ip/axilgpio/gpio_pk.vhd"]
    assert (tmp_path / "x" / "ip" / "notes.txt").read_text() == "mine"
    assert (tmp_path / "x" / "ip" / "common" / "skidbuffer.vhd").exists()


@pytest.mark.skipif(not shutil.which("ghdl"), reason="needs ghdl")
def test_exported_design_analyzes_and_elaborates_ghdl(tmp_path):
    """Exported VHDL files analyze in files.f order and all tops elaborate cleanly with GHDL."""
    pl = _plan(RS485)
    assert not pl.errors
    rs_dir = tmp_path / "rs485"
    E.write(pl, str(rs_dir))
    files = (rs_dir / E.FILELIST).read_text().split()
    assert files and all(f.endswith((".vhd", ".vhdl")) for f in files), files
    assert not any(f.endswith((".v", ".sv")) for f in files), files
    vhds = [str(rs_dir / f) for f in files]
    work = rs_dir / "work"
    work.mkdir()
    res = subprocess.run(["ghdl", "-a", "--std=93", "-Wall", f"--workdir={work}"] + vhds,
                         capture_output=True, text=True)
    assert res.returncode == 0 and not res.stderr.strip(), res.stdout + res.stderr
    for top in ("axil_xbar_SEQ_MAIN", "axil_xbar_SEQ_MAIN_pk",
                "axil_xbar_SEQ_UART", "axil_xbar_SEQ_UART_pk",
                "seq_main_cmd_seq_pk", "seq_gpio_cmd_seq_pk", "seq_uart_cmd_seq_pk",
                "hexbus_pk", "hexbus_axi",
                "uart1_pk", "uart2_pk", "gpio_pk"):
        er = subprocess.run(["ghdl", "-e", "--std=93", f"--workdir={work}", top],
                            cwd=work, capture_output=True, text=True)
        assert er.returncode == 0 and not er.stderr.strip(), (top, er.stdout + er.stderr)


def test_pure_vhdl_project_exports_no_verilog(tmp_path):
    """A project without cmd_seq/hexbus exports only .vhd files (zero .v, zero skidbuffer.v)."""
    from axil_studio.core import addrmap as A
    from axil_studio.core import axilgen as G
    from tests.helpers import tiny_spec

    gpio_lib_dir = os.path.join(ROOT, "ips", "axilgpio")
    gpio_ip = IPLibrary.load(os.path.join(gpio_lib_dir, "axilgpio.axlib.json")).entries[0].definition()
    gpio_ip.sources = SRC.rebase(gpio_ip.sources, gpio_lib_dir, str(tmp_path))
    p = Project("gpio_test", [gpio_ip], "", interconnect={"masters": [{"name": "cpu"}]})
    A.add_instance(p, gpio_ip.name, "GPIO_0")
    custom = G.to_ipblock(tiny_spec())
    p.ips.append(custom)
    A.add_instance(p, custom.name, "REG_0")
    A.readdress(p)

    pl = E.plan(p, _gens(), str(tmp_path))
    assert not pl.errors, pl.errors
    out = tmp_path / "vhdl_out"
    E.write(pl, str(out))
    listed = (out / E.FILELIST).read_text().split()
    assert listed and all(f.endswith((".vhd", ".vhdl")) for f in listed), listed
    assert not any(f.endswith((".v", ".sv")) for f in listed), listed
    assert "ip/common/skidbuffer.vhd" in listed
    assert "ip/common/reset_bridge.vhd" in listed
    if shutil.which("ghdl"):
        work = out / "work"
        work.mkdir()
        ar = subprocess.run(["ghdl", "-a", "--std=93", "-Wall", f"--workdir={work}"] + [str(out / f) for f in listed],
                            capture_output=True, text=True)
        assert ar.returncode == 0 and not ar.stderr.strip(), ar.stdout + ar.stderr
        for top in ("gpio_0_pk", f"{custom.name}_pk", "axil_xbar", "axil_xbar_pk"):
            er = subprocess.run(["ghdl", "-e", "--std=93", f"--workdir={work}", top],
                                cwd=work, capture_output=True, text=True)
            assert er.returncode == 0 and not er.stderr.strip(), (top, er.stdout + er.stderr)


def test_d9_ipwrap_exports_vhdl_and_analyzes_ghdl(tmp_path):
    """D9/D13 ipwrap IP definition exports only VHDL (core + generated regs + top wrapper)."""
    from axil_studio.core import addrmap as A
    from axil_studio.core import axilgen as G
    from axil_studio.core import regtemplate as RT

    regspec_path = os.path.join(ROOT, "ips", "axilgpio", "core", "axilgpio_regs.regspec.json")
    with open(regspec_path, encoding="utf-8") as fh:
        raw_regspec = json.load(fh)
    # Elaborate register map metadata for Project/addrmap while keeping template regspec for ipwrap export
    spec, _ = RT.elaborate(raw_regspec)
    ip = G.to_ipblock(spec)
    ip.regspec = raw_regspec
    ip.name = "GPIO_CORE"
    ip.sources = [
        "@studio/hdl/vhdl/common/skidbuffer.vhd",
        "@studio/ips/axilgpio/core/axilgpio_core.vhd",
    ]
    p = Project("d9_test", [ip], "", interconnect={"masters": [{"name": "cpu"}]})
    A.add_instance(p, ip.name, "GPIO_0")
    A.readdress(p)

    pl = E.plan(p, _gens(), os.path.dirname(regspec_path))
    assert not pl.errors, pl.errors
    out = tmp_path / "d9_out"
    E.write(pl, str(out))
    listed = (out / E.FILELIST).read_text().split()
    assert listed and all(f.endswith((".vhd", ".vhdl")) for f in listed), listed
    assert any(os.path.basename(f) == "axilgpio_core.vhd" for f in listed)
    assert "ip/common/skidbuffer.vhd" in listed
    assert "ip/common/reset_bridge.vhd" in listed
    if shutil.which("ghdl"):
        work = out / "work"
        work.mkdir()
        ar = subprocess.run(["ghdl", "-a", "--std=93", "-Wall", f"--workdir={work}"] + [str(out / f) for f in listed],
                            capture_output=True, text=True)
        assert ar.returncode == 0 and not ar.stderr.strip(), ar.stdout + ar.stderr
        wrapper_mods = []
        for frel in listed:
            if frel.startswith(f"ip/{ip.name}/"):
                txt = (out / frel).read_text(encoding="utf-8")
                import re
                wrapper_mods.extend(re.findall(r"\bentity\s+(\w+)\s+is\b", txt))
        assert wrapper_mods
        for top in wrapper_mods:
            er = subprocess.run(["ghdl", "-e", "--std=93", f"--workdir={work}", top],
                                cwd=work, capture_output=True, text=True)
            assert er.returncode == 0 and not er.stderr.strip(), (top, er.stdout + er.stderr)
