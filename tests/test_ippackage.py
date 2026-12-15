"""IP packages (core/ippackage.py) and opening one in the IP Library."""

import json
import os

import pytest

from axil_studio.core import generators as GN
from axil_studio.core import ippackage as PK
from axil_studio.core import sources as SRC
from axil_studio.core.library import IPLibrary
from axil_studio import interfaces

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_builtin_packages_follow_the_layout():
    pkgs = {p.id: p for p in PK.builtin()}
    assert {"axilgpio", "uart"} <= set(pkgs)
    for p in pkgs.values():
        assert not PK.problems(p), (p.id, PK.problems(p))
        assert p.has_generator() and p.docs()
        lib = IPLibrary.load(p.library)
        for e in lib.entries:                       # the library's HDL is in the package (or @studio)
            for s in e.ip.sources:
                path = SRC.resolve(s, os.path.dirname(p.library))
                assert os.path.isfile(path), s
                assert s.startswith("@studio/hdl/") or path.startswith(p.path("hdl")), s
    assert pkgs["uart"].has_interface()
    assert PK.of_library(pkgs["axilgpio"].library).id == "axilgpio"
    assert PK.of_library(os.path.join(ROOT, "examples", "cmd_seq", "cmd_seq.axlib.json")) is None


def test_generators_and_interfaces_found_in_packages_once():
    gens, errors = GN.discover((), [p.library for p in PK.builtin()])
    assert not errors and not gens["axilgpio"].shadowed
    assert gens["axilgpio"].folder == os.path.join(PK.BUILTIN_DIR, "axilgpio", "generator")
    found, errors = interfaces.discover((), [p.library for p in PK.builtin()])
    assert not errors and not found["uart"].shadowed
    assert found["uart"].folder == os.path.join(PK.BUILTIN_DIR, "uart", "interface")


def test_create_load_and_moved_roles(tmp_path):
    pkg = PK.create(str(tmp_path / "my_ip"), "my_ip", "My IP")
    assert pkg.library.endswith("my_ip.axlib.json") and set(pkg.roles) == {"hdl", "docs"}
    assert PK.load(str(tmp_path / "my_ip" / "hdl")).id == "my_ip"      # from a folder inside
    with pytest.raises(PK.PackageError):
        PK.create(str(tmp_path / "my_ip"), "my_ip", "My IP")
    # a repository with its own layout names its folders
    repo = tmp_path / "repo"
    (repo / "vhdl" / "rtl").mkdir(parents=True)
    (repo / "docs").mkdir()
    (repo / "docs" / "guide.pdf").write_bytes(b"")
    (repo / "docs" / "README.md").write_text("x")
    (repo / "axil-interface.json").write_text("{}")
    IPLibrary("R", str(repo / "r.axlib.json")).save()
    (repo / PK.MANIFEST).write_text(json.dumps({"format": PK.FORMAT, "id": "r", "library": "r.axlib.json",
                                                "hdl": "vhdl/rtl", "interface": "."}))
    pkg = PK.load(str(repo))
    assert pkg.path("hdl") == str(repo / "vhdl" / "rtl") and pkg.has_interface()
    assert [os.path.basename(d) for d in pkg.docs()] == ["README.md", "guide.pdf"]
    (repo / "README.md").write_text("x")
    (repo / "docs" / "sub").mkdir()
    (repo / "docs" / "sub" / "deep.pdf").write_bytes(b"")
    assert [os.path.relpath(d, repo) for d in PK.load(str(repo)).docs()] == [
        "README.md", os.path.join("docs", "README.md"), os.path.join("docs", "guide.pdf"), os.path.join("docs", "sub", "deep.pdf")]
    (repo / PK.MANIFEST).write_text(json.dumps({"format": PK.FORMAT, "id": "r", "library": "nope.axlib.json"}))
    with pytest.raises(PK.PackageError):
        PK.load(str(repo))
    with pytest.raises(PK.PackageError):
        PK.load(str(tmp_path))


def test_ip_library_opens_a_package(qapp, no_dialogs, monkeypatch):
    from PySide6.QtWidgets import QFileDialog
    from axil_studio.project import ProjectContext
    from axil_studio.tools.ip_library import IPLibraryPage

    ctx = ProjectContext(qapp)
    ctx.libraries = []
    page = IPLibraryPage(ctx)
    folder = os.path.join(PK.BUILTIN_DIR, "uart")
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a, **k: folder)
    pkg = page.open_package()
    assert pkg.id == "uart"
    lib = next(x for x in ctx.libraries if x.path and os.path.samefile(x.path, pkg.library))
    page._show(("libroot", lib, None))
    assert "uart" in page.d_sub.text() and "interface/" in page.d_sub.text()
    assert not page.docs_btn.isHidden()
    page.deleteLater()


def test_project_saved_with_the_old_uart_name_opens_as_uart():
    """The UART IP was called axiluart_phy: an old project's definition, address map, interface,
    generator blocks, @studio sources and library path open with the new name `uart`."""
    from axil_studio.core.model import Project
    data = {"format": "axil-project", "name": "old",
            "ips": [{"name": "axiluart_phy", "panel": "axiluart_phy", "hdl_gen": "axiluart_phy",
                     "sources": ["@studio/ips/axiluart_phy/hdl/axiluart_phy.v"], "registers": []}],
            "instances": [{"name": "UART1", "ip": "axiluart_phy", "base": "0x50000", "window": 4096}],
            "libraries": ["../../ips/axiluart_phy/axiluart_phy.axlib.json"],
            "hdl_gen": {"blocks": {"UART1": {"generator": "axiluart_phy", "settings": {}}}}}
    from axil_studio.core import model
    data["format"] = model.PROJECT_FORMAT
    p = Project.from_data(data)
    ip = p.ips[0]
    assert (ip.name, ip.panel, ip.hdl_gen) == ("uart", "uart", "uart")
    assert ip.sources == ["@studio/ips/uart/hdl/axiluart_phy.v"]     # the Verilog module keeps its name
    assert p.instances[0].ip == "uart" and p.definition_of(p.instances[0]) is ip
    assert p.libraries == ["../../ips/uart/uart.axlib.json"]
    assert p.hdl_gen["blocks"]["UART1"]["generator"] == "uart"
