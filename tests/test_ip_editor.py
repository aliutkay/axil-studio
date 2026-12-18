"""IP editor steps of the Register Map Editor (tools/ip_editor.py, owner-approved screens D13 / D14)."""

import json

from PySide6.QtWidgets import QToolButton
import os
import shutil

import pytest

from axil_studio.tools import ip_widgets as PW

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
    assert page.template is not None and "core" not in page.template
    assert not page.ip_steps.steps.isHidden()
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
    assert st.states == ["ok"] * 4
    st.go(STEP_SOURCE)
    assert st.source_step.loaded.isVisibleTo(st) and st.source_step.entity_cb.currentData() == "axilgpio_core"
    st.go(STEP_IFACE)
    it = st.iface_step
    assert it.gen.rowCount() == 1 and it.gen.item(0, 0).text() == "NIN"
    assert it.gen.cellWidget(0, 3).findChild(PW.Segmented).value == "param"
    sch = {r["name"]: r for c in it.schematic.cores for r in c["ins"] + c["outs"]}
    assert sch["i_clk"]["tag"] == "AXI" and sch["o_pins"]["kind"] == "reg" and sch["o_int"]["tag"] == "PIN"
    it.select("core.o_pins")
    assert it.inspector.opts[ROLE_REG].isChecked() and it.inspector.target_cb.count() >= 1
    it.view.set_value("tbl")
    it.refresh()
    assert it.ports.rowCount() == 9
    roles = {it.ports.item(r, 0).text(): it.ports.cellWidget(r, 3).currentData() for r in range(9)}
    assert roles["i_clk"] == ROLE_CLOCK and roles["o_pins"] == ROLE_REG and roles["o_int"] == ROLE_PIN
    assert it.ports.cellWidget(3, 4).currentText() == "i_indata_pins, i_changed_tgl"
    it.view.set_value("sch")
    st.go(STEP_CHECK)
    assert "entity ip0 is" in st.check_step.file_text("ip0.vhd")
    assert "entity ip0_regs is" in st.check_step.file_text("ip0_regs.vhd")
    assert st.check_step.problems.rows[0][0] == "OK"


def test_build_errors_are_listed_on_their_step(page, gpio_copy, monkeypatch):
    from axil_studio.tools.ip_editor import ROLE_NONE, STEP_CHECK, STEP_IFACE
    open_file(page, gpio_copy, monkeypatch)
    st = page.ip_steps
    page.template["connect"] = [c for c in page.template["connect"] if c["from"] != "regs.o_mask_en"]
    page.template_changed()
    assert not st.inst.ok
    assert st.states[STEP_IFACE] == "warn"
    st.go(STEP_IFACE)
    st.iface_step.view.set_value("tbl")
    st.iface_step.refresh()
    row = [st.iface_step.ports.item(r, 0).text() for r in range(9)].index("i_mask")
    assert st.iface_step.ports.cellWidget(row, 3).currentData() == ROLE_NONE
    st.go(STEP_CHECK)
    texts = st.check_step.problems.texts()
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
    default role and opens the Interface step; picking Field sends ports to Unplaced so the user
    places them into registers manually."""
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
    role = lambda name: E.port_role(d, f"core.{name}", st.inst.ends[f"core.{name}"][0], page.spec.unplaced)
    assert role("clk")[0] == E.ROLE_CLOCK and role("rst_n")[0] == E.ROLE_RESET_N
    assert role("o_led") == (E.ROLE_PIN, ["o_led"])
    # W becomes an IP parameter (and does not lock register editing because registers have no formulas)
    E.set_generic_use(d, st.inst.core.generic("W"), "param")
    page.template_changed()
    assert [p["name"] for p in d["parameters"]] == ["W"] and d["parameters"][0]["max"] == 16
    assert page.fixed_hdl == ""
    # switching back to default cleans the unused parameter; then set param again
    E.set_generic_use(d, st.inst.core.generic("W"), "default")
    page.template_changed()
    assert not d.get("parameters")
    E.set_generic_use(d, st.inst.core.generic("W"), "param")
    page.template_changed()
    assert [p["name"] for p in d["parameters"]] == ["W"]
    # assigning Field sends ports to Unplaced (no auto-created registers)
    for name in ("i_ctrl_en", "i_level", "o_count"):
        it.set_role(f"core.{name}", E.ROLE_REG)
    assert page.spec.registers == []
    assert [f.name for f in page.spec.unplaced] == ["CTRL_EN", "LEVEL", "COUNT"]
    assert [f.kind for f in page.spec.unplaced] == ["RW", "RW", "RO"]
    assert [f.core_port for f in page.spec.unplaced] == ["core.i_ctrl_en", "core.i_level", "core.o_count"]
    assert all(role(n) == (E.ROLE_REG, []) for n in ("i_ctrl_en", "i_level", "o_count"))
    assert st.states[E.STEP_IFACE] == "ok" and st.states[E.STEP_REGS] == "warn"
    # Table view handles unplaced Field targets without error
    it.view.set_value("tbl")
    it.refresh()
    assert it.ports.rowCount() == 6
    # user places each unplaced field into its own register (one by one)
    for _ in range(3):
        page._place([0], None)
    assert page.spec.unplaced == []
    assert [r.name for r in page.spec.registers] == ["CTRL_EN", "LEVEL", "COUNT"]
    assert [f.kind for r in page.spec.registers for f in r.fields] == ["RW", "RW", "RO"]
    assert st.inst.ok, st.inst.errors
    # a pin renamed, the reset made active high
    it.set_role("core.o_led", E.ROLE_PIN, "led")
    it.set_role("core.rst_n", E.ROLE_RESET)
    assert [p["name"] for p in d["pins"]] == ["led"]
    assert st.inst.ok, st.inst.errors
    assert "bus_areset <= not S_AXI_ARESETN;" in st.inst.top_vhdl
    it.view.set_value("tbl")
    it.refresh()
    assert it.ports.rowCount() == 6


def test_no_core_leaves_the_plain_editor(page):
    from axil_studio.tools.ip_editor import STEP_REGS
    page.new_ip()
    page.ip_steps.source_step.no_core()
    assert page.template is not None and "core" not in page.template
    assert not page.ip_steps.steps.isHidden()
    assert page.ip_steps.stack.currentIndex() == STEP_REGS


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
    st.iface_step.param_sec.open()
    shot("4_interface_params")
    shot("4b_interface_full", st.iface_step.body.parentWidget())
    st.iface_step.param_sec.btn.setChecked(False)
    st.iface_step.adv_sec.open()
    shot("5_interface_advanced", st.iface_step.body.parentWidget())
    st.go(E.STEP_REGS)
    shot("6_registers")
    st.go(E.STEP_CHECK)
    shot("7_check")


# ------------------------------------------------------------------ composite IP (blocks, mirror, skeleton)
COMP_DIR = os.path.join(ROOT, "tests", "data", "ip", "composite")


@pytest.fixture
def comp_copy(tmp_path):
    for f in os.listdir(COMP_DIR):
        shutil.copy(os.path.join(COMP_DIR, f), tmp_path / f)
    return tmp_path / "top.regspec.json"


def _rows(page):
    from tests.conftest import ROOT as _r  # noqa: F401
    from axil_studio.tools.regmap import ROLE, real_items
    import re
    return [(it.data(0, ROLE), it.text(1) or re.search(r"0x[0-9A-F]+", it.text(0)).group(0))
            for it in real_items(page.reg_tree)]


def _select(page, key):
    from axil_studio.tools.regmap import ROLE, real_items
    it = next(i for i in real_items(page.reg_tree) if i.data(0, ROLE) == key)
    page.reg_tree.setCurrentItem(it)


def test_composite_opens_with_block_rows(page, comp_copy, monkeypatch):
    from axil_studio.tools.ip_editor import STEP_REGS
    open_file(page, comp_copy, monkeypatch)
    assert page.ip_steps.steps.currentRow() == STEP_REGS
    rows = _rows(page)
    assert rows[0] == ("b:", "0x000") and ("ID", "0x000") in rows
    assert ("b:patgen", "0x100") in rows and ("PATGEN_CTRL", "0x100") in rows
    assert ("b:crc", "0x200") in rows and ("CRC_RESULT", "0x208") in rows
    inst = page.ip_steps.inst
    assert inst.ok, inst.errors
    assert inst.mode == "regs" and "u_crc : entity work.crc_core" in inst.top_vhdl


def test_imported_block_is_locked_until_detached(page, comp_copy, monkeypatch):
    open_file(page, comp_copy, monkeypatch)
    _select(page, "CRC_POLY")
    n = len(page._sel_reg().fields)
    page.add_field()                     # locked: nothing happens, no dialog
    assert len(page._sel_reg().fields) == n
    assert not page.add_field_btn.isEnabled()
    _select(page, "b:crc")
    assert page.block_bar.isVisible() or not page.isVisible()
    page.toggle_detach(ask=False)
    assert page.template["blocks"][1]["detached"]
    _select(page, "CRC_POLY")
    r = page._sel_reg()
    r.fields[0].reset = 0x8005
    page._mark()
    page.template_changed()
    regs = page.template["blocks"][1]["registers"]
    assert int(str(next(x for x in regs if x["name"] == "POLY")["fields"][0]["reset"]), 0) == 0x8005
    assert next(x for x in regs if x["name"] == "POLY")["offset"] == "0x04"
    assert page.ip_steps.inst.ok, page.ip_steps.inst.errors


def test_block_base_and_remove(page, comp_copy, monkeypatch):
    open_file(page, comp_copy, monkeypatch)
    _select(page, "b:crc")
    assert not page.set_block_base("crc", "0x1080")       # not aligned
    assert page.set_block_base("crc", "0x1000")
    assert ("CRC_CTRL", "0x1000") in _rows(page)
    assert page.template["blocks"][1]["base"] == "0x1000"
    _select(page, "b:crc")
    assert page.set_block_base("crc", "")
    assert "base" not in page.template["blocks"][1]
    _select(page, "b:patgen")
    page.remove_block(ask=False)
    assert [b["name"] for b in page.template["blocks"]] == ["crc"]
    assert not any(k == "PATGEN_CTRL" for k, _ in _rows(page))


def test_mirror_and_import_and_save(page, comp_copy, monkeypatch, tmp_path):
    open_file(page, comp_copy, monkeypatch)
    _select(page, "PATGEN_STATUS")
    page._select_field("BUSY")
    page.mirror_field("SUMMARY")
    summ = next(r for r in page.template["registers"] if r["name"] == "SUMMARY")
    assert {f["name"]: f.get("mirror") for f in summ["fields"]} == {"CRC": "crc.RESULT.VAL", "BUSY": "patgen.STATUS.BUSY"}
    assert "i_summary_busy       => patgen_busy" in page.ip_steps.inst.top_vhdl
    n = page.add_block(str(tmp_path / "crc.regspec.json"))
    assert n == "crc2" and ("b:crc2", "0x300") in _rows(page)
    assert page.save()
    saved = json.loads(comp_copy.read_text(encoding="utf-8"))
    assert [b["name"] for b in saved["blocks"]] == ["patgen", "crc", "crc2"]
    assert [r["name"] for r in saved["registers"]] == ["ID", "SUMMARY"]
    assert {f["name"]: f.get("mirror") for f in saved["registers"][1]["fields"]}["BUSY"] == "patgen.STATUS.BUSY"


def test_block_panel_mirror_to_unplaced(page, comp_copy, monkeypatch):
    open_file(page, comp_copy, monkeypatch)
    _select(page, "b:crc")
    assert page.blk_tiles["Base"].v.text() == "0x0200" or page.blk_tiles[next(iter(page.blk_tiles))].v.text() == "0x0200"
    names = [page.blk_map.item(k, 0).text() for k in range(page.blk_map.rowCount())]
    assert names == ["CTRL.CLEAR", "POLY", "RESULT"]
    k = names.index("POLY")
    btn = page.blk_map.cellWidget(k, 4).findChild(QToolButton)
    assert btn.isEnabled()
    n = len(page.spec.unplaced)
    btn.click()
    assert len(page.spec.unplaced) == n + 1 and page.spec.unplaced[-1].mirror == "crc.POLY.VAL"
    btn = page.blk_map.cellWidget(k, 4).findChild(QToolButton)
    assert not btn.isEnabled()
    _select(page, "SUMMARY")
    page._place([n], page._sel_reg())
    page.template_changed()
    summ = next(r for r in page.template["registers"] if r["name"] == "SUMMARY")
    assert "crc.POLY.VAL" in [f.get("mirror") for f in summ["fields"]]


def test_generate_mode_and_check_tabs(page, comp_copy, monkeypatch):
    from axil_studio.tools import ip_editor as E
    open_file(page, comp_copy, monkeypatch)
    st = page.ip_steps
    st.go(E.STEP_CHECK)
    tabs = [st.check_step.files.tabText(k) for k in range(st.check_step.files.count())]
    assert tabs == ["ip0_regs.vhd", "patgen_top.vhd (skeleton)"] or tabs == ["ip0_regs.vhd", "patgen_top.vhd (iskelet)"]
    st.go(E.STEP_SOURCE)
    st.source_step.mode_btns["wrapper"].click()
    assert "generate" not in page.template
    assert st.inst.mode == "wrapper" and any("is not driven" in e for e in st.inst.errors)
    st.go(E.STEP_IFACE)
    assert [c["inst"] for c in st.iface_step.schematic.cores] == ["u_patgen", "u_crc"]
    st.iface_step.view.set_value("tbl")
    st.iface_step.refresh()
    assert len(st.iface_step._block_widgets) == 2


def test_composite_screens_render(page, comp_copy, monkeypatch):
    from axil_studio.tools import ip_editor as E
    from PySide6.QtWidgets import QApplication
    out = os.environ.get("AXIL_SHOTS")
    open_file(page, comp_copy, monkeypatch)
    st = page.ip_steps
    for name, step, key in (("c1_source", E.STEP_SOURCE, None), ("c2_interface", E.STEP_IFACE, None),
                            ("c3_registers", E.STEP_REGS, "b:crc"), ("c4_registers_field", E.STEP_REGS, "SUMMARY"),
                            ("c5_check", E.STEP_CHECK, None)):
        st.go(step)
        if key:
            _select(page, key)
        for _ in range(3):
            QApplication.processEvents()
        img = (st.iface_step.body.parentWidget() if step == E.STEP_IFACE and out else page).grab()
        assert not img.isNull()
        if out:
            img.save(os.path.join(out, f"ip_{name}.png"))


# ------------------------------------------------------------------ regmap / IP editor bug regressions
WIDE_VHD = """library ieee;
use ieee.std_logic_1164.all;
entity wide_core is
  port (clk     : in  std_logic;
        rst_n   : in  std_logic;
        i_wide  : in  std_logic_vector(63 downto 0);
        o_flag  : out std_logic_vector(0 downto 0));
end entity wide_core;
architecture rtl of wide_core is
begin
  o_flag(0) <= i_wide(0);
end architecture rtl;
"""


def _setup_mini(page, tmp_path):
    core = tmp_path / "mini.vhd"
    core.write_text(MINI_VHD, encoding="utf-8")
    page.new_ip()
    page.ip_steps.source_step.add_path(str(core))
    return core


def test_delete_register_and_field_revert_port_to_unassigned_and_allow_readd(page, tmp_path, monkeypatch):
    from axil_studio import ui
    from axil_studio.tools import ip_editor as E
    monkeypatch.setattr(ui, "confirm", lambda *a, **k: True)
    _setup_mini(page, tmp_path)
    st = page.ip_steps
    it = st.iface_step
    for name in ("i_ctrl_en", "i_level", "o_count"):
        it.set_role(f"core.{name}", E.ROLE_REG)
    # place all 3 into one register so we can test both del_field and del_reg
    page._place([0, 1], None)    # CTRL_EN + LEVEL in REG0
    page._place([0], None)       # COUNT in its own register COUNT
    assert st.inst.ok, st.inst.errors

    # delete register COUNT (core output o_count) -> template synced, o_count becomes Unassigned (ROLE_NONE)
    _select(page, "COUNT")
    page.del_reg()
    assert [r["name"] for r in page.template["registers"]] == ["REG0"]
    assert E.port_role(page.template, "core.o_count", "src", page.spec.unplaced) == (E.ROLE_NONE, [])
    assert st.states[E.STEP_IFACE] == "warn"
    # re-assigning o_count to Field puts it back in Unplaced, and placing it restores clean build
    it.set_role("core.o_count", E.ROLE_REG)
    assert [f.name for f in page.spec.unplaced] == ["COUNT"]
    page._place([0], None)
    assert [r.name for r in page.spec.registers] == ["REG0", "COUNT"]
    assert st.inst.ok, st.inst.errors

    # delete single placed field LEVEL (core input i_level) -> i_level becomes Unassigned
    _select(page, "REG0")
    page._select_field("LEVEL")
    page.del_field()
    assert E.port_role(page.template, "core.i_level", "dst", page.spec.unplaced) == (E.ROLE_NONE, [])
    it.set_role("core.i_level", E.ROLE_REG)
    assert [f.name for f in page.spec.unplaced] == ["LEVEL"]
    _select(page, "REG0")
    page._place([0], page._sel_reg())
    assert st.inst.ok, st.inst.errors


def test_delete_unplaced_and_unplace_field_sync_with_interface(page, tmp_path, monkeypatch):
    from axil_studio import ui
    from axil_studio.tools import ip_editor as E
    monkeypatch.setattr(ui, "confirm", lambda *a, **k: True)
    _setup_mini(page, tmp_path)
    st = page.ip_steps
    it = st.iface_step
    it.set_role("core.i_level", E.ROLE_REG)
    it.set_role("core.o_count", E.ROLE_REG)
    assert [f.name for f in page.spec.unplaced] == ["LEVEL", "COUNT"]

    # delete COUNT from Unplaced -> o_count becomes Unassigned in Interface
    page.unplaced.clearSelection()
    page.unplaced.topLevelItem(1).setSelected(True)
    page.delete_unplaced()
    assert [f.name for f in page.spec.unplaced] == ["LEVEL"]
    assert E.port_role(page.template, "core.o_count", "src", page.spec.unplaced) == (E.ROLE_NONE, [])

    # explicitly mark o_count as Open -> distinct from Unassigned
    it.set_role("core.o_count", E.ROLE_UNUSED)
    assert E.port_role(page.template, "core.o_count", "src", page.spec.unplaced) == (E.ROLE_UNUSED, [])
    assert st.states[E.STEP_IFACE] == "ok"

    # place LEVEL into a register, then unplace it -> keeps core_port and returns to Field (unplaced)
    page._place([0], None)
    assert E.port_role(page.template, "core.i_level", "dst", page.spec.unplaced)[0] == E.ROLE_REG
    assert E.port_role(page.template, "core.i_level", "dst", page.spec.unplaced)[1] != []
    page.unplace_field("LEVEL", "LEVEL")
    assert len(page.spec.unplaced) == 1 and page.spec.unplaced[0].core_port == "core.i_level"
    assert E.port_role(page.template, "core.i_level", "dst", page.spec.unplaced) == (E.ROLE_REG, [])

    # clear all unplaced -> i_level becomes Unassigned
    page.clear_unplaced()
    assert page.spec.unplaced == []
    assert E.port_role(page.template, "core.i_level", "dst", page.spec.unplaced) == (E.ROLE_NONE, [])


def test_rename_move_and_wide_port_keep_connect_valid(page, tmp_path, monkeypatch):
    from axil_studio.tools import ip_editor as E, regmap
    from axil_studio.core import axilgen as G
    _setup_mini(page, tmp_path)
    st = page.ip_steps
    it = st.iface_step
    it.set_role("core.i_level", E.ROLE_REG)
    it.set_role("core.o_count", E.ROLE_REG)
    page._place([0], None)   # LEVEL
    page._place([0], None)   # COUNT
    assert st.inst.ok, st.inst.errors

    # rename register LEVEL -> THRESHOLD via edit_reg
    _select(page, "LEVEL")
    orig_r = page._sel_reg()
    monkeypatch.setattr(regmap.RegDialog, "ask", classmethod(lambda cls, *a, **k: G.RegSpec("THRESHOLD", orig_r.offset, fields=orig_r.fields)))
    page.edit_reg()
    assert st.inst.ok, st.inst.errors

    # rename field LEVEL -> LIM via edit_field
    _select(page, "THRESHOLD")
    page._select_field("LEVEL")
    orig_f = page._sel_field()[1]
    monkeypatch.setattr(regmap.FieldDialog, "ask", classmethod(lambda cls, *a, **k: G.FieldSpec("LIM", orig_f.lsb, orig_f.width, orig_f.kind)))
    page.edit_field()
    assert st.inst.ok, st.inst.errors

    # move placed field LIM into register COUNT; verify connection moved to regs.o_count_lim
    page._move_to_register("THRESHOLD", "LIM", "COUNT")
    assert E.port_role(page.template, "core.i_level", "dst", page.spec.unplaced) == (E.ROLE_REG, ["o_count_lim"])
    # drop the now-empty THRESHOLD register so the whole IP builds cleanly
    from axil_studio import ui
    monkeypatch.setattr(ui, "confirm", lambda *a, **k: True)
    _select(page, "THRESHOLD")
    page.del_reg()
    assert st.inst.ok, st.inst.errors

    # >32-bit port splits into 32-bit unplaced slices and wires cleanly; 1-bit vector keeps scalar=False
    wcore = tmp_path / "wide_core.vhd"
    wcore.write_text(WIDE_VHD, encoding="utf-8")
    page._set_clean()
    page.new_ip()
    st.source_step.add_path(str(wcore))
    flag_pin = next(p for p in page.template["pins"] if p["name"] == "o_flag")
    assert flag_pin["scalar"] is False
    it.set_role("core.i_wide", E.ROLE_REG)
    assert [(f.name, f.width, f.core_port) for f in page.spec.unplaced] == [
        ("WIDE_0", 32, "core.i_wide[31:0]"),
        ("WIDE_1", 32, "core.i_wide[63:32]"),
    ]
    page._place([0, 1], None)
    assert page.spec.unplaced == []
    assert [r.name for r in page.spec.registers] == ["WIDE_0", "WIDE_1"]
    assert st.inst.ok, st.inst.errors


def test_source_remove_readd_save_as_undo_and_dialogs(page, tmp_path, monkeypatch):
    from axil_studio.core import axilgen as G
    from axil_studio.dialogs import FieldDialog, RegDialog
    from axil_studio.tools import ip_editor as E, ip_library
    core = _setup_mini(page, tmp_path)
    st = page.ip_steps
    it = st.iface_step
    it.set_role("core.i_level", E.ROLE_REG)
    assert len(page.spec.unplaced) == 1

    # Save as -> File preserves full IP definition including unplaced + core_port
    out = tmp_path / "saved_ip.regspec.json"
    monkeypatch.setattr(ip_library.SaveAsDialog, "ask", classmethod(lambda cls, *a, **k: ("file", str(out))))
    assert page.save_as()
    saved = json.loads(out.read_text(encoding="utf-8"))
    assert saved["core"]["entity"] == "mini"
    assert saved["unplaced"][0]["core_port"] == "core.i_level"

    # Undo / Redo restores both spec and template
    page._place([0], None)
    assert page.spec.unplaced == [] and len(page.spec.registers) == 1
    assert page.undo()
    assert len(page.spec.unplaced) == 1 and page.spec.registers == []
    assert E.port_role(page.template, "core.i_level", "dst", page.spec.unplaced) == (E.ROLE_REG, [])
    assert page.redo()
    assert page.spec.unplaced == [] and len(page.spec.registers) == 1

    # remove_source clears stale entity/connect/unplaced so re-adding re-matches existing LEVEL register
    st.source_step.remove_source(0)
    assert page.template["core"]["entity"] == ""
    assert page.template["connect"] == []
    st.source_step.add_path(str(core))
    assert page.template["core"]["entity"] == "mini"
    assert E.port_role(page.template, "core.i_level", "dst", page.spec.unplaced) == (E.ROLE_REG, ["o_level"])
    assert st.inst.ok, st.inst.errors

    # RegDialog and FieldDialog preserve SystemRDL properties, mirror, core_port, W1S reset, W0C irq
    reg = G.RegSpec("WIDE", 0, regwidth=64, buffer_writes=True, external=True, mementries=16)
    rd = RegDialog(page, reg, "Edit")
    res_r = rd.apply()
    assert res_r.regwidth == 64 and res_r.buffer_writes and res_r.external and res_r.mementries == 16
    fld = G.FieldSpec("F1", 0, 4, "W1S", 0x5, hwset=True, swmod=True, mirror="crc.RESULT.VAL", core_port="core.x")
    fd = FieldDialog(page, fld, "Edit")
    assert fd.reset.isEnabled()
    res_f = fd.apply()
    assert res_f.reset == 0x5 and res_f.hwset and res_f.swmod
    assert res_f.mirror == "crc.RESULT.VAL" and res_f.core_port == "core.x"
    flg = G.FieldSpec("EV", 0, 1, "W0C", 0, irq=True)
    fd2 = FieldDialog(page, flg, "Edit")
    assert fd2.irq.isEnabled() and fd2.apply().irq is True


def test_composite_offset_bounds_mirrored_block_remove_and_unplaced_row_action(page, comp_copy, monkeypatch):
    from axil_studio.tools.regmap import C_ACT
    open_file(page, comp_copy, monkeypatch)
    # new local register stays below first block (0x100), not at max(offset)+4 inside block
    off = page._next_local_offset()
    assert off < 0x100
    _select(page, "ID")
    page.dup_reg()
    id2 = next(r for r in page.spec.registers if r.name == "ID2")
    assert id2.offset < 0x100 and page._block_of(id2) is None

    # dropping unplaced field onto a block header row is ignored
    _select(page, "b:crc")
    page.mirror_to_unplaced(next(r for r in page.spec.registers if r.name == "CRC_POLY"),
                            next(r for r in page.spec.registers if r.name == "CRC_POLY").fields[0])
    n_regs = len(page.spec.registers)
    page._drop_on_register([0], "b:crc")
    assert len(page.spec.registers) == n_regs and len(page.spec.unplaced) == 1

    # removing block crc (mirrored in SUMMARY.CRC and in unplaced) preserves local registers ID, ID2, SUMMARY
    _select(page, "b:crc")
    page.remove_block(ask=False)
    local_names = [r.name for r in page.spec.registers if page._block_of(r) is None]
    assert set(local_names) >= {"ID", "ID2", "SUMMARY"}
    assert page.spec.unplaced == []

    # multi-select in UnplacedTree: clicking row Delete button deletes ONLY that row
    from axil_studio.core import axilgen as G
    page.spec.unplaced = [G.FieldSpec("A", 0, 1, "RW"), G.FieldSpec("B", 0, 1, "RW"), G.FieldSpec("C", 0, 1, "RW")]
    page._refresh_unplaced({0, 1})
    row_actions = page.unplaced.itemWidget(page.unplaced.topLevelItem(2), 4)
    row_actions.findChildren(QToolButton)[-1].click()
    assert [f.name for f in page.spec.unplaced] == ["A", "B"]

