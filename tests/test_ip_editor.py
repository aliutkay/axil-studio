"""IP editor steps of the Register Map Editor (tools/ip_editor.py, owner-approved screens D13 / D14)."""

import json
import os
import shutil

import pytest

from tests.conftest import ROOT
from tests.helpers import hier_project

GPIO_DIR = os.path.join(ROOT, "ips", "axilgpio", "core")

MINI_VHD = """library ieee;
use ieee.std_logic_1164.all;
entity mini is
  generic (W : positive range 1 to 16 := 4);
  port (clk : in std_logic;
        rst_n : in std_logic;
        i_ctrl_en : in std_logic;
        i_level : in std_logic_vector(W-1 downto 0);
        o_count : out std_logic_vector(W-1 downto 0);
        o_led : out std_logic);
end entity mini;
architecture rtl of mini is
begin
  o_led <= i_ctrl_en;
  o_count <= i_level;
end architecture rtl;
"""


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
    from axil_studio.tools.ip_editor import ROLE_CLOCK, ROLE_PIN, ROLE_REG, STEP_CHECK, STEP_IFACE, STEP_SOURCE
    open_file(page, gpio_copy, monkeypatch)
    st = page.ip_steps
    assert page.template is not None and not st.steps.isHidden()
    assert st.inst.ok, st.inst.errors
    assert st.steps.count() == 4 and st.steps.currentRow() == STEP_IFACE
    assert [r.name for r in page.spec.registers][:4] == ["LOAD", "SET", "CLEAR", "TOGGLE"]
    assert all(st.steps.item(k).text().startswith("✓") for k in range(4))
    st.go(STEP_SOURCE)
    assert st.source_step.loaded.isVisibleTo(st) and st.source_step.entity_cb.currentData() == "axilgpio_core"
    st.go(STEP_IFACE)
    it = st.iface_step
    assert it.gen.rowCount() == 1 and it.gen.item(0, 0).text() == "NIN"
    assert it.gen.cellWidget(0, 2).currentData() == "param"
    assert it.ports.rowCount() == 9
    roles = {it.ports.item(r, 0).text(): it.ports.cellWidget(r, 3).currentData() for r in range(9)}
    assert roles["i_clk"] == ROLE_CLOCK and roles["o_pins"] == ROLE_REG and roles["o_int"] == ROLE_PIN
    assert it.ports.cellWidget(3, 4).currentText() == "i_indata_pins, i_changed_tgl"
    it.diag_btn.setChecked(True)
    page.grab()                      # paints the diagram (wires are laid out when drawn)
    assert it.diagram._wires
    st.go(STEP_CHECK)
    assert "entity ip0 is" in st.check_step.top_txt.toPlainText()
    assert "entity ip0_regs is" in st.check_step.regs_txt.toPlainText()


def test_build_errors_are_listed_on_their_step(page, gpio_copy, monkeypatch):
    from axil_studio.tools.ip_editor import ROLE_NONE, STEP_CHECK, STEP_IFACE
    open_file(page, gpio_copy, monkeypatch)
    st = page.ip_steps
    page.template["connect"] = [c for c in page.template["connect"] if c["from"] != "regs.o_mask_en"]
    page.template_changed()
    assert not st.inst.ok
    assert st.steps.item(STEP_IFACE).text().startswith("⚠")
    st.go(STEP_IFACE)
    row = [st.iface_step.ports.item(r, 0).text() for r in range(9)].index("i_mask")
    assert st.iface_step.ports.cellWidget(row, 3).currentData() == ROLE_NONE
    st.go(STEP_CHECK)
    texts = [st.check_step.problems.item(i).text() for i in range(st.check_step.problems.count())]
    assert any("core.i_mask" in t for t in texts)
    st.go(STEP_IFACE)                # the automatic roles put it back
    assert st.iface_step.auto_btn.isEnabled()
    st.iface_step.auto()
    assert st.inst.ok, st.inst.errors


def test_check_settings_change_the_registers(page, gpio_copy, monkeypatch):
    from axil_studio.tools.ip_editor import STEP_CHECK
    open_file(page, gpio_copy, monkeypatch)
    st = page.ip_steps
    st.go(STEP_CHECK)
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


def test_new_ip_from_a_vhdl_file(page, tmp_path, monkeypatch):
    """New IP… -> the Source step offers the file; choosing it reads the entity, gives every port a
    role and opens the Interface step; roles and generic uses are edited there."""
    from axil_studio.tools import ip_editor as E
    core = tmp_path / "mini.vhd"
    core.write_text(MINI_VHD, encoding="utf-8")
    page.new_ip()
    st = page.ip_steps
    assert not st.steps.isHidden() and st.steps.currentRow() == E.STEP_SOURCE
    assert st.source_step.empty.isVisibleTo(st) and not st.source_step.loaded.isVisibleTo(st)
    assert not page.dirty
    st.source_step.add_path(str(core))
    d = page.template
    assert d["core"]["entity"] == "mini" and d["core"]["sources"] == ["mini.vhd"]
    assert st.steps.currentRow() == E.STEP_IFACE
    it = st.iface_step
    role = lambda name: E.port_role(d, f"core.{name}", st.inst.ends[f"core.{name}"][0])
    assert role("clk")[0] == E.ROLE_CLOCK and role("rst_n")[0] == E.ROLE_RESET_N
    assert role("o_led") == (E.ROLE_PIN, ["o_led"])
    # W becomes an IP parameter: the pins follow it
    E.set_generic_use(d, st.inst.core.generic("W"), "param")
    page.template_changed()
    assert [p["name"] for p in d["parameters"]] == ["W"] and d["parameters"][0]["max"] == 16
    # registers made from the roles
    for name in ("i_ctrl_en", "i_level", "o_count"):
        assert E.set_port_role(d, st.inst, f"core.{name}", E.ROLE_REG, E.NEW_REGISTER)
        page.registers_from_template()
        page.template_changed()
    assert [r.name for r in page.spec.registers] == ["CTRL_EN", "LEVEL", "COUNT"]
    assert [f.kind for r in page.spec.registers for f in r.fields] == ["RW", "RW", "RO"]
    assert st.inst.ok, st.inst.errors
    # a pin renamed, a port tied to a constant, the reset made active high
    E.set_port_role(d, st.inst, "core.o_led", E.ROLE_PIN, "led")
    E.set_port_role(d, st.inst, "core.rst_n", E.ROLE_RESET)
    page.template_changed()
    assert [p["name"] for p in d["pins"]] == ["led"]
    assert st.inst.ok, st.inst.errors
    assert "bus_areset <= not S_AXI_ARESETN;" in st.inst.top_vhdl
    it.refresh()
    assert it.ports.rowCount() == 6


def test_no_core_leaves_the_plain_editor(page):
    page.new_ip()
    page.ip_steps.source_step.no_core()
    assert page.template is None and page.ip_steps.steps.isHidden()


def test_add_core_to_a_plain_map(page, tmp_path, monkeypatch):
    from axil_studio.core import axilgen as G
    core = tmp_path / "mini.vhd"
    core.write_text(MINI_VHD, encoding="utf-8")
    spec = G.ModuleSpec("mini_ip", "", [G.RegSpec("CTRL", 0, fields=[G.FieldSpec("EN", 0, 1, "RW", 0)])])
    path = tmp_path / "mini_ip.regspec.json"
    spec.save(str(path))
    open_file(page, path, monkeypatch)
    page.make_ip()
    st = page.ip_steps
    assert not st.steps.isHidden()
    st.source_step.add_path(str(core))   # clock, reset, CTRL.EN by name; the rest become pins
    assert page.template["core"]["entity"] == "mini"
    assert st.inst.ok, st.inst.errors
    assert [p["name"] for p in page.template["pins"]] == ["i_level", "o_count", "o_led"]
    assert page.save()
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["core"]["entity"] == "mini" and saved["registers"][0]["name"] == "CTRL"


def test_screens_render(page, gpio_copy, monkeypatch, tmp_path):
    """Grab every screen (offscreen) so layout problems show up as exceptions; the images go to the
    scratch folder when AXIL_SHOTS is set."""
    from axil_studio.tools import ip_editor as E
    out = os.environ.get("AXIL_SHOTS")

    from PySide6.QtWidgets import QApplication

    def shot(name, widget=None):
        for _ in range(3):
            QApplication.processEvents()
        img = (widget or page).grab()
        assert not img.isNull()
        if out:
            img.save(os.path.join(out, f"ip_{name}.png"))
    page.new_ip()
    shot("1_source_empty")
    core = tmp_path / "mini.vhd"
    core.write_text(MINI_VHD, encoding="utf-8")
    page.ip_steps.source_step.add_path(str(core))
    shot("1b_new_ip_interface")
    page._set_clean()                # no 'save changes?' question when the GPIO file opens
    open_file(page, gpio_copy, monkeypatch)
    st = page.ip_steps
    st.go(E.STEP_SOURCE)
    shot("2_source_loaded")
    st.go(E.STEP_IFACE)
    shot("3_interface")
    st.iface_step.diag_btn.setChecked(True)
    st.iface_step.param_sec.open()
    shot("4_interface_diagram_params")
    shot("4b_interface_full", st.iface_step.body.parentWidget())
    st.iface_step.diag_btn.setChecked(False)
    st.iface_step.param_sec.btn.setChecked(False)
    st.iface_step.adv_sec.open()
    shot("5_interface_advanced", st.iface_step.body.parentWidget())
    st.go(E.STEP_REGS)
    shot("6_registers")
    st.go(E.STEP_CHECK)
    shot("7_check")
