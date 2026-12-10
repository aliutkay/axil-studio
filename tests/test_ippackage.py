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
    assert {"axilgpio", "axiluart_phy"} <= set(pkgs)
    for p in pkgs.values():
        assert not PK.problems(p), (p.id, PK.problems(p))
        assert p.has_generator() and p.docs()
        lib = IPLibrary.load(p.library)
        for e in lib.entries:                       # the library's HDL is in the package (or @studio)
            for s in e.ip.sources:
                path = SRC.resolve(s, os.path.dirname(p.library))
                assert os.path.isfile(path), s
                assert s.startswith("@studio/hdl/") or path.startswith(p.path("hdl")), s
    assert pkgs["axiluart_phy"].has_interface()
    assert PK.of_library(pkgs["axilgpio"].library).id == "axilgpio"
    assert PK.of_library(os.path.join(ROOT, "examples", "cmd_seq", "cmd_seq.axlib.json")) is None


def test_generators_and_interfaces_found_in_packages_once():
    gens, errors = GN.discover((), [p.library for p in PK.builtin()])
    assert not errors and not gens["axilgpio"].shadowed
    assert gens["axilgpio"].folder == os.path.join(PK.BUILTIN_DIR, "axilgpio", "generator")
    found, errors = interfaces.discover((), [p.library for p in PK.builtin()])
    assert not errors and not found["axiluart_phy"].shadowed
    assert found["axiluart_phy"].folder == os.path.join(PK.BUILTIN_DIR, "axiluart_phy", "interface")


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
    folder = os.path.join(PK.BUILTIN_DIR, "axiluart_phy")
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a, **k: folder)
    pkg = page.open_package()
    assert pkg.id == "axiluart_phy"
    lib = next(x for x in ctx.libraries if x.path and os.path.samefile(x.path, pkg.library))
    page._show(("libroot", lib, None))
    assert "axiluart_phy" in page.d_sub.text() and "interface/" in page.d_sub.text()
    assert not page.docs_btn.isHidden()
    page.deleteLater()
