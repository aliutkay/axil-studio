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
    assert "SEQ_UART" in page.sl_port._cells[0][1].text()           # S0 · axil_xbar_SEQ_UART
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
    assert len(acts) == 5 and all("SEQ_GPIO" in a for a in acts)
    assert any(a.startswith("Command sequencer") for a in acts)       # a sequencer without the type choice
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
    # the tree: the main bus's master on top, every block under the block that drives it; a
    # connection is a knot on a row of its own under its driver, before the slaves
    from axil_studio.tools.system_builder import CONN, KNOT
    U = Qt.ItemDataRole.UserRole
    root = page.tree.topLevelItem(0)
    assert page.tree.topLevelItemCount() == 1 and root.data(0, U) == ("proj",)
    hexbus = root.child(0)
    assert root.childCount() == 1 and hexbus.data(0, U) == ("master", "", 0)
    assert hexbus.data(0, CONN) == ("", False)                # hexbus → SEQ_MAIN: a direct link
    link = hexbus.child(0)
    assert link.data(0, U) == ("conn", "") and link.data(0, KNOT) == ("", False)
    assert link.text(0).strip() == "direct link"
    main = hexbus.child(1)
    assert main.data(0, U) == ("inst", "SEQ_MAIN") and main.data(0, CONN) == ("SEQ_MAIN", True)
    assert [main.child(k).data(0, U) for k in range(main.childCount())] == [
        ("conn", "SEQ_MAIN"), ("inst", "SEQ_GPIO"), ("inst", "SEQ_UART")]
    assert main.child(0).text(0).strip() == "axil_xbar_SEQ_MAIN · 1×2"
    knots = {name: xbar for _, name, xbar in page.tree._knots()}
    assert knots == {"": False, "SEQ_MAIN": True, "SEQ_GPIO": False, "SEQ_UART": True}
    # the knot (tree) and the badge (diagram) open the same menu; picking a type sets it
    page.select_node(("conn", "SEQ_MAIN"))
    seen = [[x.text() for x in page.build_link_menu().actions()]]
    assert page.node == ("conn", "SEQ_MAIN") and page.tree.link_sel == "SEQ_MAIN"
    assert page.ic.system.link_sel == "SEQ_MAIN"
    assert any("need an interconnect" in t for t in seen[0])
    page.select_node(("conn", "SEQ_GPIO"))
    page.set_connection("xbar")
    assert {n: x for _, n, x in page.tree._knots()}["SEQ_GPIO"] is True
    page.set_connection("auto")
    assert {n: x for _, n, x in page.tree._knots()}["SEQ_GPIO"] is False
    page.select_node(("proj",))
    assert page.inspector.currentIndex() == 2
    page.select_node(("inst", "SEQ_MAIN"))
    assert page.inspector.currentIndex() == 3 and page.br_ports._cells[1][1].text() == "M0 · axil_xbar_SEQ_MAIN"
    page._select_own_conn()
    assert page.node == ("conn", "SEQ_MAIN") and page.inspector.currentIndex() == 0
    assert page.bus_title.text() == "axil_xbar_SEQ_MAIN" and page.xbar_form.isVisibleTo(page)
    # views
    page.show_view("pins")
    assert page.stack.currentIndex() == 1 and page.ic.view_cb.currentData() == "level"
    page.show_view("system")
    assert page.ic.view_cb.currentData() == "system"
    wires = page.ic.system._wires
    assert any(w[4] == "d" and w[5] == "" for w in wires)            # hexbus wired straight to SEQ_MAIN
    page.select_instance("GPIO")
    assert page.stack.currentIndex() == 0 and page.am._sel_inst().name == "GPIO"
    w.close()


def test_tree_with_several_masters(qapp, no_dialogs):
    """Several masters on one connection: the first drives it, the others hang under it and join
    its line, the connection gets a row of its own (named after the interconnect) and the slaves
    follow it."""
    from PySide6.QtCore import Qt
    from axil_studio import hub
    from axil_studio.project import ProjectContext
    from axil_studio.tools.system_builder import CONN, JOIN, KNOT
    U = Qt.ItemDataRole.UserRole
    ctx = ProjectContext(qapp)
    ctx.project = p = Project.load(RS485)
    p.interconnect = dict(p.interconnect or {}, masters=[{"name": "hexbus"}, {"name": "DMA0"}])
    u = p.get_instance("SEQ_UART")
    u.xbar = dict(u.xbar or {}, masters=["UART_DMA"])
    page = hub.ToolWindow(ctx, "system", owned=False).page
    page._fill_tree()
    root = page.tree.topLevelItem(0)
    assert root.data(0, U) == ("proj",) and root.childCount() == 1    # the first master, DMA0 joins it
    hexbus = root.child(0)
    rows = [hexbus.child(k) for k in range(hexbus.childCount())]
    assert [r.data(0, U) for r in rows] == [("master", "", 1), ("conn", ""), ("inst", "SEQ_MAIN")]
    assert rows[0].data(0, JOIN) and rows[1].data(0, KNOT) == ("", True)
    assert rows[1].text(0).strip() == A.xbar_module(p, None) + " · 2×1"
    assert hexbus.data(0, CONN) == ("", True)
    main = rows[2]
    uart = next(main.child(k) for k in range(main.childCount()) if main.child(k).text(0) == "SEQ_UART")
    kids = [uart.child(k).data(0, U) for k in range(uart.childCount())]
    assert kids == [("master", "SEQ_UART", 1), ("conn", "SEQ_UART"), ("inst", "UART1"), ("inst", "UART2")]
    knots = {name: xbar for _, name, xbar in page.tree._knots()}
    assert knots[""] is True and knots["SEQ_UART"] is True
    # the knot sits on the connection's row, on the line of the block that drives it
    k = next(c for c, name, _ in page.tree._knots() if name == "")
    r = page.tree.visualItemRect(rows[1])
    assert abs(k.y() - r.center().y()) < 1 and abs(k.x() - page.tree._x(hexbus)) < 1
    # the other masters stand in line with the first one: their line runs through them
    dma = rows[0]
    assert abs(page.tree._x(dma) - page.tree._x(hexbus)) < 1
    page.tree.setCurrentItem(rows[1])
    assert page.node == ("conn", "") and page.tree.link_sel == ""


def test_closed_rows_hide_their_knots(qapp, no_dialogs):
    from axil_studio import hub
    from axil_studio.project import ProjectContext
    ctx = ProjectContext(qapp)
    ctx.project = Project.load(RS485)
    page = hub.ToolWindow(ctx, "system", owned=False).page
    page.sync()
    main = page.tree.topLevelItem(0).child(0).child(1)
    assert {n for _, n, _ in page.tree._knots()} == {"", "SEQ_MAIN", "SEQ_GPIO", "SEQ_UART"}
    page.tree.toggle(main)
    assert {n for _, n, _ in page.tree._knots()} == {""}     # no knot left at the top of the view


def test_diagram_is_symmetric(qapp, no_dialogs):
    """Every interconnect sits on its masters' middle, which is its slaves' middle: the line from the
    block that drives it meets it halfway, and a bridge sits in the middle of what it drives (also
    with an extra master)."""
    from axil_studio.tools.xbar_diagram import SystemDiagram
    p = Project.load(RS485)
    p.get_instance("SEQ_UART").xbar = {"module": "", "masters": ["UART_DMA"]}    # two masters
    for mode in ("simple", "axi"):
        d = SystemDiagram()
        d.set_project(p, mode, "", None)
        assert d.error is None
        boxes = {x[0]: r for k, r, x in d._items if k == "x"}
        ms = {}
        for a, b, y, label, side, _ in d._wires:
            if side == "m":
                ms.setdefault(b, []).append(y)
        sl = {}
        for a, b, y, label, side, _ in d._wires:
            if side == "s":
                sl.setdefault(a, []).append(y)
        for name, r in boxes.items():
            m, s = ms[r.left()], sl[r.right()]
            mid = (min(m) + max(m)) / 2
            assert abs(r.center().y() - mid) < 0.6, (mode, name)
            assert abs((min(s) + max(s)) / 2 - mid) < 0.6, (mode, name)


def test_ip_settings_in_the_inspector(qapp, tmp_path, monkeypatch):
    """An instance whose IP has an HDL generator shows its settings in the right panel and configures
    it from there (here: a UART PHY instance)."""
    from axil_studio import hub
    from axil_studio.core import generators as GN
    from axil_studio.dialogs import BridgeDialog
    from axil_studio.project import ProjectContext
    from axil_studio.tools import gen_config
    ctx = ProjectContext(qapp)
    ctx.project = Project.load(RS485)
    GN.blocks(ctx.project).pop("UART1", None)
    w = hub.ToolWindow(ctx, "system", owned=False)
    page = w.page
    inst = ctx.project.get_instance("UART1")
    page.select_node(("inst", inst.name), "tree")
    assert not page.gen_box.isHidden() and page.gen_btn.isEnabled()
    assert "defaults" in page.gen_card.note.text()
    calls = []

    def fake_start(parent, project, gens, name, done, failed):
        calls.append(name)
        gid = "hexbus_axil_top" if name == "hexbus" else "axiluart_phy"
        done(name, gid, {"settings": {"baud": 9600}, "params": {"LGFLEN": 4}, "summary": "9600",
                                    "info": [["Baud", "9600"]]}, False)
        return None
    monkeypatch.setattr(gen_config, "start", fake_start)
    page.configure_ip()
    assert calls == [inst.name]
    assert GN.blocks(ctx.project)[inst.name]["info"] == [["Baud", "9600"]]
    page.select_node(("inst", inst.name), "tree")
    assert "defaults" not in page.gen_card.note.text()
    assert page.gen_card.state.text() == "configured" and not page.gen_card.tiles_w.isHidden()
    # the master with a generator (hexbus) has its card on the connection page
    page.select_node(("master", "", 0), "tree")
    assert not page.m_gen_box.isHidden() and page.m_gen_card.btn.isEnabled()
    page.configure_master()
    assert calls[-1] == "hexbus"
    # Add -> Command sequencer: the dialog opens with the sequencer type chosen
    seen = {}

    def ask(cls, parent, *args, **kw):
        seen.update(kw)
        return None
    monkeypatch.setattr(BridgeDialog, "ask", classmethod(ask))
    page.am.add_sequencer()
    assert seen.get("kind") == "cmd_seq"
