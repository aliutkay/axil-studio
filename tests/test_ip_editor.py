"""IP editor steps of the Register Map Editor (tools/ip_editor.py, owner-approved screens D13 / D14)."""

import json
import os
import shutil

import pytest

from tests.conftest import ROOT
from tests.helpers import hier_project

GPIO_DIR = os.path.join(ROOT, "ips", "axilgpio", "core")


@pytest.fixture
def ctx(qapp, no_dialogs):
    from axil_studio.project import ProjectContext
    c = ProjectContext()
    c.project = hier_project()
    c.history.reset(c._snapshot())
    return c


@pytest.fixture
def page(ctx):
    from axil_studio.tools import regmap
    p = regmap.RegMapEditorPage(ctx)
    p.resize(1300, 850)
    return p


@pytest.fixture
def gpio_copy(tmp_path):
    for f in ("axilgpio_regs.regspec.json", "axilgpio_core.vhd"):
        shutil.copy(os.path.join(GPIO_DIR, f), tmp_path / f)
    return tmp_path / "axilgpio_regs.regspec.json"


def open_file(page, path, monkeypatch):
    from axil_studio.tools import regmap
    monkeypatch.setattr(regmap.QFileDialog, "getOpenFileName", staticmethod(lambda *a, **k: (str(path), "")))
    page.open_spec()


def test_plain_map_shows_only_registers(page, tmp_path, monkeypatch):
    from axil_studio.core import axilgen as G
    from axil_studio.tools.ip_editor import STEP_REGS
    spec = G.ModuleSpec("plain", "", [G.RegSpec("CTRL", 0, fields=[G.FieldSpec("EN", 0, 1, "RW")])])
    path = tmp_path / "plain.regspec.json"
    spec.save(str(path))
    open_file(page, path, monkeypatch)
    assert page.template is None
    assert page.ip_steps.steps.isHidden()
    assert page.ip_steps.stack.currentIndex() == STEP_REGS
    assert [r.name for r in page.spec.registers] == ["CTRL"]


def test_gpio_definition_loads_with_steps(page, gpio_copy, monkeypatch):
    from axil_studio.tools.ip_editor import STEP_CHECK, STEP_CONNECT, STEP_CORE
    open_file(page, gpio_copy, monkeypatch)
    st = page.ip_steps
    assert page.template is not None and not st.steps.isHidden()
    assert st.inst.ok, st.inst.errors
    assert [r.name for r in page.spec.registers][:4] == ["LOAD", "SET", "CLEAR", "TOGGLE"]
    assert page.lock_banner.isVisibleTo(page) is not None and "template" in page.fixed_hdl
    assert all(st.steps.item(k).text().startswith("✓") for k in range(5))
    st.steps.setCurrentRow(STEP_CORE)
    assert st.core_step.gen.rowCount() == 1 and st.core_step.gen.item(0, 0).text() == "NIN"
    assert st.core_step.ports.rowCount() == 9
    st.steps.setCurrentRow(STEP_CONNECT)
    assert st.connect_step.conns.table.rowCount() == len(page.template["connect"])
    page.grab()                      # paints the diagram (wires are laid out when drawn)
    assert st.connect_step.diagram._wires
    st.steps.setCurrentRow(STEP_CHECK)
    assert "entity ip0 is" in st.check_step.top_txt.toPlainText()
    assert "entity ip0_regs is" in st.check_step.regs_txt.toPlainText()


def test_build_errors_are_listed_on_their_step(page, gpio_copy, monkeypatch):
    from axil_studio.tools.ip_editor import STEP_CHECK, STEP_CONNECT
    open_file(page, gpio_copy, monkeypatch)
    st = page.ip_steps
    page.template["connect"] = [c for c in page.template["connect"] if c["from"] != "regs.o_mask_en"]
    page.template_changed()
    assert not st.inst.ok
    assert st.steps.item(STEP_CONNECT).text().startswith("⚠")
    st.steps.setCurrentRow(STEP_CHECK)
    texts = [st.check_step.problems.item(i).text() for i in range(st.check_step.problems.count())]
    assert any("core.i_mask" in t for t in texts)
    # the suggestions put it back
    st.steps.setCurrentRow(STEP_CONNECT)
    assert st.connect_step.apply_btn.isEnabled()
    st.connect_step.apply()
    assert st.inst.ok, st.inst.errors


def test_check_settings_change_the_registers(page, gpio_copy, monkeypatch):
    from axil_studio.tools.ip_editor import STEP_CHECK
    open_file(page, gpio_copy, monkeypatch)
    st = page.ip_steps
    st.steps.setCurrentRow(STEP_CHECK)
    st.check_step._edits["NIN"].setText("0")
    st.check_step._values_changed()
    assert "ALT" in " ".join(r.name for r in page.spec.registers)
    assert st.inst.ok and st.inst.core is None


def test_save_round_trips_the_definition(page, gpio_copy, monkeypatch):
    before = json.loads(gpio_copy.read_text(encoding="utf-8"))
    open_file(page, gpio_copy, monkeypatch)
    assert page.save()
    after = json.loads(gpio_copy.read_text(encoding="utf-8"))
    assert after == before
    page.template["pins"][0]["desc"] = "Output pins"
    page.template_changed()
    assert page.dirty and page.save()
    assert json.loads(gpio_copy.read_text(encoding="utf-8"))["pins"][0]["desc"] == "Output pins"


def test_add_core_to_a_plain_map(page, tmp_path, monkeypatch):
    from axil_studio.core import axilgen as G
    core = tmp_path / "mini.vhd"
    core.write_text("library ieee;\nuse ieee.std_logic_1164.all;\nentity mini is\n  port (clk : in std_logic;\n"
                    "        rst_n : in std_logic;\n        i_ctrl_en : in std_logic;\n        o_led : out std_logic);\n"
                    "end entity mini;\narchitecture rtl of mini is\nbegin\n  o_led <= i_ctrl_en;\nend architecture rtl;\n",
                    encoding="utf-8")
    spec = G.ModuleSpec("mini_ip", "", [G.RegSpec("CTRL", 0, fields=[G.FieldSpec("EN", 0, 1, "RW", 0)])])
    path = tmp_path / "mini_ip.regspec.json"
    spec.save(str(path))
    open_file(page, path, monkeypatch)
    page.make_ip()
    st = page.ip_steps
    assert not st.steps.isHidden()
    page.template["core"]["sources"] = ["mini.vhd"]
    page.template_changed()
    st.core_step.refresh()
    assert page.template["core"]["entity"] == "mini"
    st.connect_step.apply()          # clock, reset, CTRL.EN by name; o_led becomes a pin
    assert st.inst.ok, st.inst.errors
    assert [p["name"] for p in page.template["pins"]] == ["o_led"]
    assert page.save()
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["core"]["entity"] == "mini" and saved["registers"][0]["name"] == "CTRL"


def test_screens_render(page, gpio_copy, monkeypatch):
    """Grab every step (offscreen) so layout problems show up as exceptions; the images go to the
    scratch folder when AXIL_SHOTS is set."""
    open_file(page, gpio_copy, monkeypatch)
    out = os.environ.get("AXIL_SHOTS")
    for k in range(5):
        page.ip_steps.steps.setCurrentRow(k)
        img = page.grab()
        assert not img.isNull()
        if out:
            img.save(os.path.join(out, f"ip_editor_step{k}.png"))
