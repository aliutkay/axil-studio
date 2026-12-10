"""System Builder: the address map and the interconnect of the project in one tool.

One window for everything about the system's buses: which IP instances, external slaves and
subsystems sit where (base addresses, windows, port order: the address map) and how every bus is
connected (masters, crossbar or direct link, module names, port style). Left: the buses of the
system and the address-map defaults. Centre, three views of the same system: the address map
(memory strip and the editable address tree), the whole-system diagram and the selected bus with
its pins. Right: the selected bus: its connection (Auto / Crossbar / Direct), crossbar settings,
masters and slave ports.

The editing logic is that of the former Address Map Editor and Interconnect Configurator
(tools/address_map.py, tools/interconnect.py); this page lays their widgets out together and keeps
the selection in step. Other tools still ask for "addrmap" or "interconnect": both open this one.
"""

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QAction, QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import (QButtonGroup, QFormLayout, QHBoxLayout, QMenu, QPushButton, QSplitter,
                               QStackedWidget, QTabBar, QVBoxLayout, QWidget)

from axil_studio import theme, ui
from axil_studio.core import addrmap as A
from axil_studio.core import regmap_xlsx
from axil_studio.i18n import tr
from axil_studio.tools.address_map import BRIDGE, AddressMapPage
from axil_studio.tools.base import ToolPage
from axil_studio.tools.interconnect import InterconnectPage

VIEWS = ("map", "system", "pins")
MODES = (("auto", tr("Auto")), ("xbar", tr("Crossbar")), ("direct", tr("Direct")))


class _AddressMap(AddressMapPage):
    """The address-map half; its widgets are shown by the System Builder."""

    def __init__(self, ctx, owner):
        self.owner = None
        super().__init__(ctx, owner)
        self.owner = owner

    def open_tool(self, tool_id):
        return self.owner.open_tool(tool_id)

    def _refresh(self, select=None):
        super()._refresh(select)
        if self.owner is not None:
            self.owner.sync()


class _Interconnect(InterconnectPage):
    """The interconnect half; its widgets are shown by the System Builder."""

    def __init__(self, ctx, owner):
        self.owner = None
        super().__init__(ctx, owner)
        self.owner = owner

    def open_tool(self, tool_id):
        return self.owner.open_tool(tool_id)

    def edit_address_map(self, instance=None):
        self.owner.select_instance(instance)
        return self.owner.window()

    def _refresh(self):
        super()._refresh()
        if self.owner is not None:
            self.owner.sync()


class RoleLegend(QWidget):
    """One swatch per block role, in the diagram's colours."""

    ROLES = (("master", tr("Master")), ("bridge", tr("Subsystem")), ("ip", tr("Slave IP")),
             ("ext", tr("External slave")), ("xbar", tr("Crossbar")))

    def sizeHint(self):
        return QSize(220, 22 * ((len(self.ROLES) + 1) // 2) + 4)

    def paintEvent(self, _):
        t = theme.manager().tokens
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        col_w = self.width() / 2
        for k, (kind, text) in enumerate(self.ROLES):
            x, y = (k % 2) * col_w, (k // 2) * 22 + 4
            f, b, _ = theme.block_colors(kind, t)
            p.setPen(QPen(QColor(b), 1.4))
            p.setBrush(QColor(f))
            p.drawRoundedRect(QRectF(x + 1, y + 3, 16, 12), 3, 3)
            p.setPen(QColor(t["text"]))
            p.drawText(QRectF(x + 24, y, col_w - 26, 18), Qt.AlignmentFlag.AlignVCenter, text)


class SystemBuilderPage(ToolPage):
    tool_id = "system"
    title = "System Builder"
    short_title = "System Builder"
    subtitle = tr("The system's buses in one place: addresses, subsystems, masters and how every bus is connected.")
    description = tr("Address map and interconnect together: IP instances, external slaves and subsystems with automatic or fixed base addresses and windows, the masters of every bus and its connection (a crossbar only where one is needed, or a direct link), with overlap checks, a whole-system and a per-bus pin diagram (PDF, draw.io), Excel, C header and assembler include exports; the HDL Generator writes the crossbars.")
    icon_name = "interconnect"
    hub_text = tr("Addresses, masters and bus connections")

    def __init__(self, ctx, parent=None):
        super().__init__(ctx, parent)
        self._syncing = False
        self.am = _AddressMap(ctx, self)
        self.ic = _Interconnect(ctx, self)
        for page in (self.am, self.ic):
            page.hide()
        am, ic = self.am, self.ic

        # ---- top bar: one set of commands
        bar = self.header
        bar.add(tr("Add slave from IP Library…"), "plus", am.add_ip,
                tr("Pick an IP in the IP Library and add it to the selected bus (an IP can be added several times: <IP>_0, <IP>_1 …)"))
        bar.add(tr("Add external slave…"), "plus", am.add_external,
                tr("Add a slave that has no register map in the project (e.g. a memory, a ready-made IP)"))
        bar.add(tr("Add {0}…").format(BRIDGE), "plus", am.add_bridge,
                tr("Add a sub-bus with its own interconnect behind it"))
        bar.add(tr("Add master"), "plus", ic.add_master, tr("New master on the selected bus"))
        bar.sep()
        am.regs_btn = bar.add(tr("Edit register map"), "regmap", am.edit_regs,
                              tr("Open the selected IP's register map in the Register Map Editor"))
        bar.sep()
        bar.add(tr("Import (.xbar.json)…"), "folder", ic.import_xbar,
                tr("Take the selected interconnect's settings from an .xbar.json file (settings are kept in the project)"))
        self.export_btn = bar.add(tr("Export"), "save", None, tr("Excel, C header, assembler include, .xbar.json, diagram"))
        em = QMenu(self.export_btn)
        a = em.addAction(tr("Export to Excel…"), am.export_xlsx)
        a.setEnabled(regmap_xlsx.available())
        em.addAction(tr("C header…"), am.export_header)
        em.addAction(tr("Assembler include…"), am.export_asm_include)
        em.addSeparator()
        em.addAction(tr("Export (.xbar.json)…"), ic.export_xbar)
        em.addSeparator()
        em.addAction(tr("Diagram as PDF…"), lambda: ic.export_diagram("pdf"))
        em.addAction(tr("Diagram as draw.io…"), lambda: ic.export_diagram("drawio"))
        self.export_btn.setMenu(em)
        ic.gen_btn = self.gen_btn = bar.add_right(ui.button(
            tr("Show HDL"), "generator", "primary", ic.show_hdl,
            tr("The crossbar wrappers are made and exported by the HDL Generator")))

        split = QSplitter(Qt.Orientation.Horizontal)
        split.setChildrenCollapsible(False)

        # ---- left: buses, address-map defaults, legend
        left = ui.Card(margins=14, spacing=8)
        left.lay.addWidget(ui.section(tr("BUSES"), tr("The top bus and every subsystem. A bus is a crossbar only where it needs one (more than one master or slave), unless its connection says otherwise.")))
        ic.level_tree.setMaximumHeight(16777215)
        ic.level_tree.setMinimumHeight(150)
        left.lay.addWidget(ic.level_tree, 2)
        left.lay.addWidget(ui.Divider())
        left.lay.addWidget(ui.section(tr("START ADDRESS"), tr("Automatic slaves are placed from this address, in list order, aligned to their windows (inside a subsystem: after its own window). A typed address is locked; the lock next to an address locks it or makes it automatic again.")))
        left.lay.addWidget(am.start_ed)
        left.lay.addWidget(ui.section(tr("DEFAULT WINDOW"), tr("Every slave without a hand-set size gets this window (larger when its IP needs more). A size chosen in the Size column, or its lock, keeps that slave's size.")))
        left.lay.addWidget(am.window_cb)
        left.lay.addWidget(ui.Divider())
        self.legend = RoleLegend()
        left.lay.addWidget(self.legend)
        left.lay.addStretch(1)
        left.setMinimumWidth(250)
        split.addWidget(left)

        # ---- centre: address map / diagram / pins
        centre = ui.Card(margins=0, spacing=0)
        self.views = QTabBar()
        self.views.setDrawBase(False)
        self.views.setExpanding(False)
        for text in (tr("Address map"), tr("Diagram"), tr("Pins")):
            self.views.addTab(text)
        self.views.setTabToolTip(0, tr("Memory strip and the address tree: names, addresses, sizes, port order and subsystems"))
        self.views.setTabToolTip(1, tr("The whole system: every bus, crossbar and direct link; M marks the master end of a link, S the slave end"))
        self.views.setTabToolTip(2, tr("The selected bus's crossbar with the pins of the generated HDL"))
        vrow = QHBoxLayout()
        vrow.setContentsMargins(12, 8, 12, 0)
        vrow.addWidget(self.views)
        vrow.addStretch(1)
        centre.lay.addLayout(vrow)
        self.stack = QStackedWidget()
        mp = QWidget()
        ml = QVBoxLayout(mp)
        ml.setContentsMargins(14, 10, 14, 12)
        ml.setSpacing(8)
        ml.addWidget(am.map)
        ml.addWidget(am.tree, 1)
        srow = QHBoxLayout()
        srow.setSpacing(4)
        srow.addWidget(ui.button(tr("Add slave from IP Library…"), "plus", "ghost", am.add_ip))
        srow.addWidget(ui.button(tr("Add external slave…"), "plus", "ghost", am.add_external))
        srow.addWidget(ui.button(tr("Add {0}…").format(BRIDGE), "plus", "ghost", am.add_bridge))
        srow.addStretch(1)
        srow.addWidget(ui.button(tr("Sort by address"), None, "ghost", am.sort_slaves,
                                 tr("Order every bus (port numbers) by address")))
        srow.addWidget(ui.button("↑", None, "ghost", lambda: am.move(-1), tr("Move up in the bus")))
        srow.addWidget(ui.button("↓", None, "ghost", lambda: am.move(1), tr("Move down in the bus")))
        ml.addLayout(srow)
        self.stack.addWidget(mp)
        ic.view_cb.hide()                       # the view tabs choose system / pins
        self.stack.addWidget(ic.dia_tab)
        centre.lay.addWidget(self.stack, 1)
        self.views.currentChanged.connect(self._view_changed)
        split.addWidget(centre)

        # ---- right: the selected bus
        right = ui.Card(margins=14, spacing=8)
        right.lay.addWidget(ic.level_title)
        right.lay.addWidget(ui.section(tr("CONNECTION"), tr("Auto: a crossbar only when the bus has more than one master or slave; with one of each the master is wired straight to the slave. Crossbar: always a crossbar (address decoding with decode errors, room for more ports). Direct: no crossbar; only with one master and one slave.")))
        mrow = QHBoxLayout()
        mrow.setSpacing(0)
        self.mode_group = QButtonGroup(self)
        self.mode_btns = {}
        for k, (key, text) in enumerate(MODES):
            b = QPushButton(text)
            b.setCheckable(True)
            b.setProperty("segment", "first" if k == 0 else "last" if k == len(MODES) - 1 else "mid")
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            self.mode_group.addButton(b, k)
            self.mode_btns[key] = b
            mrow.addWidget(b, 1)
        self.mode_group.idClicked.connect(lambda k: self.set_connection(MODES[k][0]))
        right.lay.addLayout(mrow)
        self.conn_note = ui.label("", "muted", wrap=True)
        right.lay.addWidget(self.conn_note)
        form = QFormLayout()
        form.setHorizontalSpacing(12)
        form.setVerticalSpacing(8)
        form.addRow(tr("Module name"), ic.module_ed)
        form.addRow("Wrapper", ic.style_cb)
        right.lay.addLayout(form)
        right.lay.addWidget(ui.Divider())
        mh = QHBoxLayout()
        mh.addWidget(ui.label(tr("MASTERS"), "section"))
        mh.addStretch(1)
        mh.addWidget(ui.button(tr("Add master"), "plus", "ghost", ic.add_master, tr("New master on this bus")))
        right.lay.addLayout(mh)
        right.lay.addWidget(ic.master_tbl)
        right.lay.addWidget(ic.master_note)
        right.lay.addWidget(ui.Divider())
        right.lay.addWidget(ui.label(tr("SLAVE PORTS"), "section"))
        right.lay.addWidget(ic.slave_note)
        right.lay.addWidget(ic.slave_tbl, 1)
        right.setMinimumWidth(330)
        split.addWidget(right)

        split.setStretchFactor(0, 0)
        split.setStretchFactor(1, 1)
        split.setStretchFactor(2, 0)
        split.setSizes([270, 820, 370])
        self.body.addWidget(split, 1)

        self.issues = ui.IssueList(tr("No errors"))
        # keep the address tree, the bus list and the diagram on the same selection
        am.tree.itemSelectionChanged.connect(self._tree_selected)
        ic.level_tree.currentItemChanged.connect(lambda *_: self._bus_selected())
        ic.system.instClicked.connect(self.am.select_instance)
        ic.system.levelClicked.connect(lambda n: n and self.am.select_instance(n))
        self.sync()

    # ================================================================ menus
    def build_menus(self, menubar):
        m = menubar.addMenu(tr("&System"))
        win = self.window()
        am, ic = self.am, self.ic
        for text, slot in ((tr("Add slave from IP Library…"), am.add_ip), (tr("Add external slave…"), am.add_external),
                           (tr("Add {0}…").format(BRIDGE), am.add_bridge), (tr("Add master"), ic.add_master),
                           (None, None),
                           (tr("Sort by address"), am.sort_slaves),
                           (tr("Lock / unlock every address"), am.toggle_all_addr_locks),
                           (tr("Lock / unlock every size"), am.toggle_all_size_locks), (None, None),
                           (tr("Edit register map"), am.edit_regs), (None, None),
                           (tr("Address map"), lambda: self.show_view("map")),
                           (tr("Diagram"), lambda: self.show_view("system")),
                           (tr("Pins"), lambda: self.show_view("pins")), (None, None),
                           (tr("Export to Excel…"), am.export_xlsx), (tr("C header…"), am.export_header),
                           (tr("Assembler include…"), am.export_asm_include),
                           (tr("Import (.xbar.json)…"), ic.import_xbar), (tr("Export (.xbar.json)…"), ic.export_xbar),
                           (None, None), (tr("Show HDL (HDL Generator)"), ic.show_hdl)):
            if text is None:
                m.addSeparator()
                continue
            a = QAction(text, win)
            a.triggered.connect(slot)
            m.addAction(a)

    # ================================================================ other tools
    def open_tool(self, tool_id):
        if tool_id in ("addrmap", "interconnect", self.tool_id):
            return self.window()
        return super().open_tool(tool_id)

    def select_instance(self, name):
        """Show an entry of the address map (used by every tool that edits an address)."""
        self.show_view("map")
        if name:
            self.am.select_instance(name)

    def select_level(self, name):
        """Select a bus ("" = the top bus); a subsystem's row is selected in the address tree too."""
        self.ic.select_level(name)
        self._bus_selected()

    def show_view(self, view):
        self.views.setCurrentIndex(VIEWS.index(view))

    @property
    def proj(self):
        return self.ctx.project

    # ================================================================ selection
    def _view_changed(self, k):
        if k == 0:
            self.stack.setCurrentIndex(0)
            return
        self.stack.setCurrentIndex(1)
        self.ic.view_cb.setCurrentIndex(0 if k == 1 else 1)

    def _tree_selected(self):
        if self._syncing or self.am._loading:
            return
        inst = self.am._sel_inst()
        if inst is None:
            return
        bus = inst if inst.bridge else self.proj.parent_of(inst)
        name = bus.name if bus is not None else ""
        if name != self.ic.level_name:
            self._syncing = True
            try:
                self.ic.select_level(name)
            finally:
                self._syncing = False

    def _bus_selected(self):
        if self._syncing or self.ic._loading:
            return
        name = self.ic.level_name
        cur = self.am._sel_inst()
        if name and (cur is None or cur.name != name):
            self._syncing = True
            try:
                self.am.select_instance(name)
            finally:
                self._syncing = False

    # ================================================================ connection
    def set_connection(self, mode):
        b = self.ic.level
        if b is None:
            d = self.ic._top()
            if mode == "auto":
                d.pop("connect", None)
            else:
                d["connect"] = mode
            self.proj.interconnect = d
        else:
            x = dict(b.xbar or {})
            if mode == "auto":
                x.pop("connect", None)
            else:
                x["connect"] = mode
            b.xbar = x or None
        self.ic._after_change()

    def sync(self):
        """After either half redrew: connection buttons, combined problems."""
        if not hasattr(self, "mode_btns"):
            return
        proj = self.proj
        b = self.ic.level
        mode = A.connect_mode(proj, b)
        needs = A.needs_xbar(proj, b)
        xbar = A.has_xbar(proj, b)
        self.mode_btns[mode].setChecked(True)
        self.mode_btns["direct"].setEnabled(not needs or mode == "direct")
        self.mode_btns["direct"].setToolTip("" if not needs else tr("A direct link needs one master and one slave"))
        items = proj.level(b)
        slave = items[0].name if items else "—"
        nm = len(A.xbar_masters(proj, b))
        if mode == "direct" and needs:
            text = tr("Direct is not possible: {0} masters and {1} slaves. Choose Auto or Crossbar.").format(nm, len(items))
        elif not items:
            text = tr("No slaves on this bus yet.")
        elif xbar and mode == "xbar" and not needs:
            text = tr("Always a crossbar, even with one master and one slave: addresses are decoded (decode error outside the slave's window) and more ports can be added later.")
        elif xbar:
            text = tr("Auto: {0} masters and {1} slaves, so this bus is a crossbar.").format(nm, len(items))
        else:
            text = (tr("{0}one master and one slave: the master is wired straight to {1}, no crossbar is generated. Nothing decodes addresses then: an access outside {1}'s window still reaches {1} instead of a decode error; choose Crossbar for that check.")
                    .format(tr("Auto: ") if mode == "auto" else "", slave))
        self.conn_note.setText(text)
        errs = self.ic.all_errors() if proj.instances else [
            tr("Address map is empty: add a slave from the IP Library, an external slave or a subsystem.")]
        if not errs:
            n = len(A.xbar_levels(proj))
            direct = len(A.levels(proj)) - n
            self.issues.ok_text = (self.am.issues.ok_text + " · " + tr("{0} crossbars").format(n)
                                   + (" · " + tr("{0} direct links").format(direct) if direct else ""))
        self.issues.set_issues(errs)
        self.gen_btn.setEnabled(not errs)

    def on_project_modified(self):
        self.sync()

    def on_project_replaced(self):
        self.sync()

    def on_theme(self):
        self.issues.retint()
        self.legend.update()
