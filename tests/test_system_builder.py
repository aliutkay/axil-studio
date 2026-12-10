"""System Builder: address map + interconnect in one tool, and the per-bus connection mode."""

import os

from axil_studio.core import addrmap as A
from axil_studio.core.model import Project
from tests.conftest import ROOT

RS485 = os.path.join(ROOT, "examples", "cmd_seq_rs485", "rs485_terminal.axproj.json")


def test_connection_mode_core(tmp_path):
    p = Project.load(RS485)
    main = p.get_instance("SEQ_MAIN")
    gpio = p.get_instance("SEQ_GPIO")
    # Auto: top (hexbus -> SEQ_MAIN) and SEQ_GPIO (-> GPIO) are direct links, the others crossbars
    assert not A.has_xbar(p, None) and not A.has_xbar(p, gpio) and A.has_xbar(p, main)
    assert [b.name if b else "" for b in A.xbar_levels(p)] == ["SEQ_MAIN", "SEQ_UART"]
    assert A.xbar_of(p, main) == (None, None)
    assert A.endpoint(p, p.get_instance("SEQ_GPIO")).name == "GPIO"
    # always a crossbar
    p.interconnect = dict(p.interconnect or {}, connect="xbar")
    gpio.xbar = {"connect": "xbar"}
    assert A.has_xbar(p, None) and A.has_xbar(p, gpio)
    assert A.xbar_of(p, main) == (None, 0)
    path = tmp_path / "p.axproj.json"
    p.save(str(path))
    q = Project.load(str(path))
    assert A.connect_mode(q, None) == "xbar" and A.connect_mode(q, q.get_instance("SEQ_GPIO")) == "xbar"
    # direct where a crossbar is needed is an error
    q.get_instance("SEQ_UART").xbar = {"connect": "direct"}
    assert A.has_xbar(q, q.get_instance("SEQ_UART"))
    assert any("direct link" in e for e in A.validate(q))


def test_main_bus_auto_needs_a_decoding_slave():
    """Auto wires the main bus straight to its one slave only when that slave decodes the whole
    address itself (a command sequencer); a plain IP gets a crossbar in front, so a wrong address
    still gets DECERR. The sequencer's own decoding comes with the project."""
    from axil_studio.core import cmdseq
    from axil_studio.core.model import Project as P
    p = P.load(RS485)
    assert not A.has_xbar(p, None)                                  # hexbus -> SEQ_MAIN (cmd_seq)
    prm = cmdseq.address_params(p.get_instance("SEQ_MAIN"), p)
    assert prm["ADDR_CHECK"] == "1" and prm["FWD_MASK"] == "32'hFFF80000"
    g = cmdseq.address_params(p.get_instance("SEQ_GPIO"), p)        # no crossbar: GPIO's window only
    assert g["FWD_BASE"] == "32'h00030000" and g["FWD_MASK"] == "32'hFFFFF000"
    assert "ADDR_CHECK" not in cmdseq.address_params(p.get_instance("SEQ_GPIO"))
    from axil_studio.core.model import IPInstance
    q = P()
    q.instances.append(IPInstance("EXT0", "", 0, span=0x100))
    assert len(q.level(None)) == 1 and A.has_xbar(q, None)         # a plain slave: crossbar
    q.interconnect = {"connect": "direct"}
    assert not A.has_xbar(q, None)                                  # unless Direct is chosen


def test_page(qapp, no_dialogs):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QPushButton
    from axil_studio import hub
    from axil_studio.project import ProjectContext
    from axil_studio.tools import TOOLS_BY_ID, resolve
    from axil_studio.tools.system_builder import SystemBuilderPage
    assert "addrmap" not in TOOLS_BY_ID and "interconnect" not in TOOLS_BY_ID
    assert resolve("addrmap") == resolve("interconnect") == "system"
    ctx = ProjectContext(qapp)
    ctx.project = Project.load(RS485)
    w = hub.ToolWindow(ctx, "interconnect", owned=False)          # an old link opens the System Builder
    page = w.page
    assert isinstance(page, SystemBuilderPage)
    assert not page.issues._issues
    # the main bus: Auto -> direct link
    page.select_level("")
    assert page.mode_btns["auto"].isChecked() and page.mode_btns["direct"].isEnabled()
    assert not A.has_xbar(ctx.project, None)              # SEQ_MAIN (cmd_seq) decodes the address
    page.set_connection("xbar")
    assert A.has_xbar(ctx.project, None)
    assert page.mode_btns["xbar"].isChecked()
    page.set_connection("auto")
    assert "connect" not in (ctx.project.interconnect or {})
    # selection follows: a slave selects its bus, a bus selects its subsystem row
    page.am.select_instance("UART1")
    assert page.ic.level_name == "SEQ_UART"
    assert page.node == ("inst", "UART1") and page.inspector.currentIndex() == 1
    assert "SEQ_UART" in page.sl_conn.text()
    assert page.tree.currentItem().text(0) == "UART1"
    page.select_level("SEQ_UART")
    assert page.inspector.currentIndex() == 0
    assert not page.mode_btns["direct"].isEnabled()          # two slaves need a crossbar
    page.select_level("SEQ_GPIO")
    assert page.am._sel_inst().name == "SEQ_GPIO"
    # the top bar holds no add / edit commands: those are in the System panel's Add menu
    texts = {b.text() for b in page.header.findChildren(QPushButton)}
    assert not any(t.startswith("Add") or "register map" in t for t in texts)
    page._fill_add_menu(page.add_menu, True)
    acts = [a.text() for a in page.add_menu.actions() if a.text()]
    assert len(acts) == 4 and all("SEQ_GPIO" in a for a in acts)
    page.search.setText("uart2")
    shown = []
    def walk(it):
        if not it.isHidden():
            shown.append(it.text(0))
        for k in range(it.childCount()):
            walk(it.child(k))
    walk(page.tree.topLevelItem(0))
    assert "UART2" in shown and "GPIO" not in shown
    page.search.clear()
    # the tree: the project on top, connections beside the slaves they reach (not one level deeper)
    root = page.tree.topLevelItem(0)
    assert root.data(0, Qt.ItemDataRole.UserRole) == ("proj",)
    kids = [root.child(k).data(0, Qt.ItemDataRole.UserRole) for k in range(root.childCount())]
    assert kids == [("master", "", 0), ("conn", ""), ("inst", "SEQ_MAIN")]
    main = root.child(2)
    assert [main.child(k).data(0, Qt.ItemDataRole.UserRole) for k in range(main.childCount())] == [
        ("conn", "SEQ_MAIN"), ("inst", "SEQ_GPIO"), ("inst", "SEQ_UART")]
    assert "hexbus → SEQ_MAIN" in root.child(1).text(0) and "axil_xbar_SEQ_MAIN" in main.child(0).text(0)
    page.select_node(("proj",))
    assert page.inspector.currentIndex() == 2
    page.select_node(("inst", "SEQ_MAIN"))
    assert page.inspector.currentIndex() == 3 and "axil_xbar_SEQ_MAIN" in page.br_conn.text()
    page._select_own_conn()
    assert page.node == ("conn", "SEQ_MAIN") and page.inspector.currentIndex() == 0
    assert page.bus_title.text() == "axil_xbar_SEQ_MAIN" and page.xbar_form.isVisibleTo(page)
    # views
    page.show_view("pins")
    assert page.stack.currentIndex() == 1 and page.ic.view_cb.currentData() == "level"
    page.show_view("system")
    assert page.ic.view_cb.currentData() == "system"
    wires = page.ic.system._wires
    assert any(side == "d" for *_, side in wires)            # hexbus wired straight to SEQ_MAIN
    page.select_instance("GPIO")
    assert page.stack.currentIndex() == 0 and page.am._sel_inst().name == "GPIO"
    w.close()
