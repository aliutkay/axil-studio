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
    for lib in ("examples/cmd_seq/cmd_seq.axlib.json", "ips/axilgpio/axilgpio.axlib.json",
                "ips/axiluart_phy/axiluart_phy.axlib.json"):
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
    src = Project.load(os.path.join(EX, "gpio_demo.axproj.json")).ips[0]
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
    assert pl.groups == ["common", "axilgpio", "axiluart_phy", "hexbus", "interconnect", "cmd_seq"]
    shared = {i.name for i in pl.in_group("common")}
    # skidbuffer: GPIO, UART PHY and axilxbar; rxuartlite / txuartlite: UART PHY and the hexbus master
    assert shared == {"skidbuffer.v", "rxuartlite.v", "txuartlite.v"}
    uart = [i.name for i in pl.in_group("axiluart_phy")]
    assert uart.index("axiluart_phy.v") < uart.index("uart1_pk.v")     # sources before the blocks
    assert not any(n.endswith(("_inst.v", "_tb.v", ".md", ".json")) for n in names)


def test_conflicting_files_stop_the_export(tmp_path):
    p = Project.load(RS485)
    other = tmp_path / "skidbuffer.v"
    other.write_text("module skidbuffer; endmodule\n")
    p.get_ip("axilgpio").sources = p.get_ip("axilgpio").sources + [str(other)]
    pl = E.plan(p, _gens(), os.path.dirname(RS485))
    assert any("skidbuffer.v" in e for e in pl.errors)
    with pytest.raises(E.ExportError):
        E.write(pl, str(tmp_path / "out"))
    assert not (tmp_path / "out").exists()
    # the same file reached through another path is not a conflict: one copy
    same = tmp_path / "copy" / "skidbuffer.v"
    same.parent.mkdir()
    shutil.copy(os.path.join(ROOT, "hdl", "v2005", "common", "skidbuffer.v"), same)
    p.get_ip("axilgpio").sources[-1] = str(same)
    assert not E.plan(p, _gens(), os.path.dirname(RS485)).errors


def test_missing_source_is_an_error():
    p = Project.load(RS485)
    p.get_ip("axilgpio").sources.append("nowhere/gone.v")
    assert any("gone.v" in e for e in E.plan(p, _gens(), os.path.dirname(RS485)).errors)


def test_write_keeps_unchanged_files_and_cleans_up_only_its_own(tmp_path):
    out = str(tmp_path / "x")
    p = Project.load(RS485)
    pl = E.plan(p, _gens(), os.path.dirname(RS485))
    res = E.write(pl, out)
    assert len(res["written"]) == len(pl.items) and not res["unchanged"]
    m = json.loads((tmp_path / "x" / E.MANIFEST).read_text())
    assert [f["path"] for f in m["files"]] == [i.rel for i in pl.items]
    (tmp_path / "x" / "ip" / "notes.txt").write_text("mine")        # a user file: never touched
    stamp = os.path.getmtime(os.path.join(out, "ip", "axilgpio", "axilgpio.v"))
    res = E.write(pl, out)
    assert not res["written"] and len(res["unchanged"]) == len(pl.items)
    assert os.path.getmtime(os.path.join(out, "ip", "axilgpio", "axilgpio.v")) == stamp
    # the GPIO goes: its files are removed, one changed by hand stays
    (tmp_path / "x" / "ip" / "axilgpio" / "gpio_pk.v").write_text("// edited\n")
    for inst in [i for i, _ in p.walk() if i.ip == "axilgpio"]:
        inst.ip = ""                                      # an external slave now
    res = E.write(E.plan(p, _gens(), os.path.dirname(RS485)), out)
    assert "ip/axilgpio/axilgpio.v" in res["removed"] and res["kept"] == ["ip/axilgpio/gpio_pk.v"]
    assert (tmp_path / "x" / "ip" / "notes.txt").read_text() == "mine"
    assert (tmp_path / "x" / "ip" / "common" / "skidbuffer.v").exists() or \
        (tmp_path / "x" / "ip" / "axiluart_phy" / "skidbuffer.v").exists()


@pytest.mark.skipif(not shutil.which("iverilog"), reason="needs iverilog")
def test_exported_design_compiles(tmp_path):
    """Everything files.f lists compiles together: nothing missing, no module twice."""
    pl = _plan(RS485)
    E.write(pl, str(tmp_path))
    files = [str(tmp_path / f) for f in (tmp_path / E.FILELIST).read_text().split()]
    res = subprocess.run(["iverilog", "-g2005", "-o", os.devnull] + files, capture_output=True, text=True)
    assert res.returncode == 0, res.stderr[-3000:]
