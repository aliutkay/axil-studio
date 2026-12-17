"""Tests for scripts/bump_version.py."""

import importlib.util
import os
import subprocess

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "scripts", "bump_version.py")

_SPEC = importlib.util.spec_from_file_location("bump_version", SCRIPT)
bump_version = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(bump_version)


@pytest.mark.parametrize("path, expected", [
    ("axil_studio/__init__.py", True),
    ("axil_studio/core/model.py", True),
    ("studio.py", True),
    ("requirements.txt", True),
    ("ips/uart/vhdl/uart.vhd", True),
    ("hdl/v2005/interconnect/axilxbar.v", True),
    ("generators/sdk/axil_gen.py", True),
    ("interfaces/cmd_seq/app.py", True),
    (r".\axil_studio\hub.py", True),
    ("docs/ROADMAP_VHDL.md", False),
    ("tests/test_bump_version.py", False),
    (".github/workflows/tests.yml", False),
    (".githooks/pre-commit", False),
    ("scripts/bump_version.py", False),
    ("examples/gpio_demo.axproj.json", False),
    ("README.md", False),
    ("CHANGELOG.md", False),
    ("ips/uart/docs/README.md", False),
    ("hdl/v2005/README.md", False),
    ("ips/uart/vhdl/reports/sweep.log", False),
    ("axil_studio/NOTES.MD", False),
    ("", False),
])
def test_is_app_path(path, expected):
    assert bump_version.is_app_path(path) is expected


def _git(repo, *args):
    return subprocess.run(
        ["git", *args], cwd=repo, check=True, capture_output=True, text=True,
    )


def _init_repo(tmp_path, monkeypatch):
    init_file = tmp_path / "axil_studio" / "__init__.py"
    init_file.parent.mkdir(parents=True)
    init_file.write_text('APP_VERSION = "0.1.101"\n', encoding="utf-8", newline="\n")

    _git(tmp_path, "init")
    _git(tmp_path, "config", "user.name", "Test")
    _git(tmp_path, "config", "user.email", "test@example.com")
    _git(tmp_path, "add", "axil_studio/__init__.py")
    _git(tmp_path, "commit", "--no-verify", "-m", "init")

    monkeypatch.setattr(bump_version, "ROOT", str(tmp_path))
    monkeypatch.setattr(bump_version, "INIT", str(init_file))
    return init_file


def _stage_file(repo, rel_path, content="x\n"):
    target = repo / rel_path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8", newline="\n")
    _git(repo, "add", rel_path)


def test_hook_docs_only_no_bump(tmp_path, monkeypatch):
    init_file = _init_repo(tmp_path, monkeypatch)
    _stage_file(tmp_path, "docs/VHDL_CODING_RULES.md")
    _stage_file(tmp_path, "CHANGELOG.md")

    assert bump_version.main(["--hook"]) == 0
    assert 'APP_VERSION = "0.1.101"' in init_file.read_text(encoding="utf-8")


@pytest.mark.parametrize("rel_path", [
    "axil_studio/hub.py",
    "studio.py",
    "requirements.txt",
])
def test_hook_app_file_bumps_and_stages_init(tmp_path, monkeypatch, rel_path):
    init_file = _init_repo(tmp_path, monkeypatch)
    _stage_file(tmp_path, rel_path)

    assert bump_version.main(["--hook"]) == 0
    assert 'APP_VERSION = "0.1.102"' in init_file.read_text(encoding="utf-8")
    staged = _git(tmp_path, "diff", "--cached", "--name-only").stdout.splitlines()
    assert "axil_studio/__init__.py" in staged


def test_hook_markdown_under_ips_no_bump(tmp_path, monkeypatch):
    init_file = _init_repo(tmp_path, monkeypatch)
    _stage_file(tmp_path, "ips/uart/docs/README.md")

    assert bump_version.main(["--hook"]) == 0
    assert 'APP_VERSION = "0.1.101"' in init_file.read_text(encoding="utf-8")


def test_hook_skips_when_app_version_already_staged(tmp_path, monkeypatch):
    init_file = _init_repo(tmp_path, monkeypatch)
    init_file.write_text('APP_VERSION = "0.2.0"\n', encoding="utf-8", newline="\n")
    _git(tmp_path, "add", "axil_studio/__init__.py")
    _stage_file(tmp_path, "studio.py")

    assert bump_version.main(["--hook"]) == 0
    assert 'APP_VERSION = "0.2.0"' in init_file.read_text(encoding="utf-8")


@pytest.mark.parametrize("rel_path", [
    "tests/test_sample.py",
    ".github/workflows/tests.yml",
    ".githooks/pre-commit",
    "scripts/helper.py",
    "examples/demo.axproj.json",
])
def test_hook_other_non_app_dirs_no_bump(tmp_path, monkeypatch, rel_path):
    init_file = _init_repo(tmp_path, monkeypatch)
    _stage_file(tmp_path, rel_path)

    assert bump_version.main(["--hook"]) == 0
    assert 'APP_VERSION = "0.1.101"' in init_file.read_text(encoding="utf-8")


def test_manual_mode_always_bumps_without_staging(tmp_path, monkeypatch):
    init_file = _init_repo(tmp_path, monkeypatch)
    _stage_file(tmp_path, "docs/VHDL_CODING_RULES.md")

    assert bump_version.main([]) == 0
    assert 'APP_VERSION = "0.1.102"' in init_file.read_text(encoding="utf-8")
    staged = _git(tmp_path, "diff", "--cached", "--name-only").stdout.splitlines()
    assert "axil_studio/__init__.py" not in staged
