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
    assert len(acts) == 5 and all("SEQ_GPIO" in a for a in acts)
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


def _with_driver(p, parent="SEQ_MAIN", target="SEQ_UART", name="SEQ_LOG"):
    from axil_studio.core.model import IPInstance
    seq = IPInstance(name, bridge=True, kind="cmd_seq", self_window=0x10000, drives=target,
                     xbar={"module": "", "masters": []})
    p.level(p.get_instance(parent) if parent else None).append(seq)
    A.readdress(p)
    return seq


def test_sequencer_drives_another_subsystem(tmp_path):
    """A command sequencer without slaves of its own is one more master of a subsystem's interconnect
    (after the subsystem itself, before the extra masters); it drives only a subsystem beside it or
    below it, so there is no loop."""
    from axil_studio.core import cmdseq
    p = Project.load(RS485)
    uart = p.get_instance("SEQ_UART")
    uart.xbar = dict(uart.xbar or {}, masters=["UART_DMA"])
    seq = _with_driver(p)
    assert A.validate(p) == []
    assert [d.name for d in A.drivers_of(p, uart)] == ["SEQ_LOG"]
    assert [m.name for m in A.xbar_masters(p, uart)] == ["SEQ_UART", "SEQ_LOG", "UART_DMA"]
    assert A.driven(p, seq) is uart and A.window_of(p, seq) == 0x10000
    assert not A.has_xbar(p, seq) and cmdseq.forward_window(p, seq) == (1, 0)
    assert "MASTER1 of axil_xbar_SEQ_UART" in cmdseq.instance_template(seq, p)
    # siblings and what is below them only
    main, gpio = p.get_instance("SEQ_MAIN"), p.get_instance("SEQ_GPIO")
    assert [b.name for b in A.drive_targets(p, seq)] == ["SEQ_GPIO", "SEQ_UART"]
    assert not A.can_drive(p, seq, main) and not A.can_drive(p, seq, seq)
    top = _with_driver(p, None, "SEQ_GPIO", "SEQ_TOP")
    assert A.can_drive(p, top, main) and A.can_drive(p, top, gpio)
    assert not A.can_drive(p, top, seq)                    # a sequencer that drives is no target
    inner = _with_driver(p, "SEQ_GPIO", "SEQ_MAIN", "SEQ_IN")
    assert any("cannot drive SEQ_MAIN" in e for e in A.validate(p))
    inner.drives = "NOPE"
    assert any("not a subsystem" in e for e in A.validate(p))
    p.get_instance("SEQ_GPIO").children.remove(inner)
    # it keeps its link through a save
    path = tmp_path / "p.axproj.json"
    p.save(str(path))
    q = Project.load(str(path))
    assert q.get_instance("SEQ_LOG").drives == "SEQ_UART" and q.get_instance("SEQ_TOP").drives == "SEQ_GPIO"
    assert [m.name for m in A.xbar_masters(q, q.get_instance("SEQ_GPIO"))] == ["SEQ_GPIO", "SEQ_TOP"]
    assert A.has_xbar(q, q.get_instance("SEQ_GPIO"))       # two masters need an interconnect
    # holding slaves and driving at once is an error
    seq = q.get_instance("SEQ_LOG")
    from axil_studio.core.model import IPInstance
    seq.children.append(IPInstance("X0", "", 0, span=0x100))
    assert any("cannot hold slaves" in e for e in A.validate(q))


def test_tree_of_a_driving_sequencer(qapp, no_dialogs):
    """The tree: the driven subsystem names its other master (↗ also drives this); the sequencer
    opens the shared interconnect with the subsystem's slaves greyed; rows open and close."""
    from PySide6.QtCore import Qt
    from axil_studio import hub
    from axil_studio.project import ProjectContext
    from axil_studio.tools.system_builder import JOIN, KNOT, REF
    U = Qt.ItemDataRole.UserRole
    ctx = ProjectContext(qapp)
    ctx.project = p = Project.load(RS485)
    _with_driver(p)
    page = hub.ToolWindow(ctx, "system", owned=False).page
    page.sync()
    items = {}

    def walk(it):
        items.setdefault(it.data(0, U), []).append(it)
        for k in range(it.childCount()):
            walk(it.child(k))
    walk(page.tree.topLevelItem(0))
    assert page.tree.topLevelItem(0).data(0, U) == ("proj",)
    uart = next(i for i in items[("inst", "SEQ_UART")] if not i.data(0, REF))
    kids = [uart.child(k) for k in range(uart.childCount())]
    assert [k.data(0, U) for k in kids] == [("inst", "SEQ_LOG"), ("conn", "SEQ_UART"), ("inst", "UART1"), ("inst", "UART2")]
    assert kids[0].data(0, REF) == "bridge" and kids[0].data(0, JOIN) and kids[0].text(2) == "also drives this"
    assert "M" not in kids[0].text(2) and kids[1].text(0).strip() == "axil_xbar_SEQ_UART · 2×2"
    log = next(i for i in items[("inst", "SEQ_LOG")] if not i.data(0, REF))
    rows = [log.child(k) for k in range(log.childCount())]
    assert [r.data(0, U) for r in rows] == [("inst", "SEQ_UART"), ("conn", "SEQ_UART"), ("inst", "UART1"), ("inst", "UART2")]
    assert rows[1].data(0, KNOT) == ("SEQ_UART", True) and rows[1].text(2) == "shared ↗"
    assert rows[2].data(0, REF) == "dim" and rows[3].data(0, REF) == "dim"
    # a click on a "↗" row selects the block it names, on its own row
    page.tree.setCurrentItem(rows[0])
    cur = page.tree.currentItem()                          # (the tree was filled again)
    assert page.node == ("inst", "SEQ_UART") and cur.text(0) == "SEQ_UART" and not cur.data(0, REF)
    # the inspector: what it drives, and the Drives choice
    page.select_node(("inst", "SEQ_LOG"))
    assert "MASTER1 of axil_xbar_SEQ_UART" in page.br_conn.text()
    assert page.br_drives_row.isVisibleTo(page) and page.br_drives.currentData() == "SEQ_UART"
    page.br_drives.setCurrentIndex(page.br_drives.findData(""))
    page._set_drives(0)
    assert p.get_instance("SEQ_LOG").drives == ""
    # open / close keeps across a refill
    main = page.tree.topLevelItem(0).child(0).child(1)
    assert main.data(0, U) == ("inst", "SEQ_MAIN") and page.tree._opens(main)
    page.tree.toggle(main)
    page.sync()
    main = page.tree.topLevelItem(0).child(0).child(1)
    assert not main.isExpanded()
    # a click on empty space shows the project
    page.tree.emptyClicked.emit()
    assert page.node == ("proj",) and page.inspector.currentIndex() == 2


def test_rename_and_remove_follow_the_driven_subsystem(qapp, no_dialogs, monkeypatch):
    from axil_studio import hub, ui
    from axil_studio.project import ProjectContext
    ctx = ProjectContext(qapp)
    ctx.project = p = Project.load(RS485)
    seq = _with_driver(p)
    page = hub.ToolWindow(ctx, "system", owned=False).page
    am = page.am
    assert am._rename(p.get_instance("SEQ_UART"), "SEQ_U2")
    assert seq.drives == "SEQ_U2"
    monkeypatch.setattr(ui, "confirm", lambda *a, **k: True)
    am.delete_slave(p.get_instance("SEQ_U2"))
    assert seq.drives == ""


def test_add_a_driving_sequencer(qapp, no_dialogs, monkeypatch):
    from PySide6.QtWidgets import QInputDialog
    from axil_studio import hub
    from axil_studio.project import ProjectContext
    ctx = ProjectContext(qapp)
    ctx.project = p = Project.load(RS485)
    page = hub.ToolWindow(ctx, "system", owned=False).page
    page.select_node(("inst", "SEQ_MAIN"))
    seen = {}

    def pick(_parent, _title, _label, items, *_a):
        seen["items"] = list(items)
        return "SEQ_UART", True
    monkeypatch.setattr(QInputDialog, "getItem", pick)
    page.add_driver()
    assert seen["items"] == ["SEQ_GPIO", "SEQ_UART"]
    seq = p.get_instance(page.node[1])
    assert seq.sequencer and seq.drives == "SEQ_UART" and p.parent_of(seq).name == "SEQ_MAIN"
    assert A.validate(p) == []


def test_diagram_draws_a_driving_sequencer_once(qapp, no_dialogs):
    """The sequencer is one block, where it sits; a line runs from its M port to its master port on
    the interconnect it drives (also when that one sits deeper, along a free row)."""
    from axil_studio import hub
    from axil_studio.project import ProjectContext
    ctx = ProjectContext(qapp)
    ctx.project = p = Project.load(RS485)
    _with_driver(p)
    _with_driver(p, None, "SEQ_UART", "SEQ_TOP")
    page = hub.ToolWindow(ctx, "system", owned=False).page
    page.show_view("system")
    page.sync()
    d = page.ic.system
    for mode in ("simple", "axi", "packed"):
        d.set_project(p, mode, "", None)
        assert d.error is None
        blocks = [x[2][0].name for x in d._items if x[0] == "b"]
        masters = [x[2][2] for x in d._items if x[0] == "m"]
        assert blocks.count("SEQ_LOG") == 1 and "SEQ_LOG" not in masters and "SEQ_TOP" not in masters
        routes = {r[3]: r for r in d._routes}
        assert set(routes) == {"SEQ_LOG", "SEQ_TOP"}
        xbar = next(r for k, r, x in d._items if k == "x" and x[0] == "SEQ_UART")
        rects = {x[0].name: r for k, r, x in d._items if k == "b"}
        for name, (pts, label, lvl, _n) in routes.items():
            assert lvl == "SEQ_UART" and label in ("M1", "M2")
            assert pts[0].x() == rects[name].right() and pts[-1].x() == xbar.left()
            assert xbar.top() < pts[-1].y() < xbar.bottom()
            assert all(a.x() == b.x() or a.y() == b.y() for a, b in zip(pts, pts[1:]))
        assert len(routes["SEQ_TOP"][0]) == 6               # along a free row: it sits higher up
        assert {r[1] for r in routes.values()} == {"M1", "M2"}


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
    block that drives it meets it halfway, and a bridge sits in the middle of what it drives."""
    from axil_studio.tools.xbar_diagram import SystemDiagram
    p = Project.load(RS485)
    _with_driver(p, None, "SEQ_UART", "SEQ_TOP")
    for mode in ("simple", "axi"):
        d = SystemDiagram()
        d.set_project(p, mode, "", None)
        assert d.error is None
        boxes = {x[0]: r for k, r, x in d._items if k == "x"}
        ms = {}
        for a, b, y, label, side, _ in d._wires:
            if side == "m":
                ms.setdefault(b, []).append(y)
        for _pts, label, lvl, _n in d._routes:
            ms.setdefault(_pts[-1].x(), []).append(_pts[-1].y())
        sl = {}
        for a, b, y, label, side, _ in d._wires:
            if side == "s":
                sl.setdefault(a, []).append(y)
        for name, r in boxes.items():
            m, s = ms[r.left()], sl[r.right()]
            mid = (min(m) + max(m)) / 2
            assert abs(r.center().y() - mid) < 0.6, (mode, name)
            assert abs((min(s) + max(s)) / 2 - mid) < 0.6, (mode, name)
