"""System Builder: the address map and the interconnect of the project in one tool.

One window for everything about the system's buses: which IP instances, external slaves and
subsystems sit where (base addresses, windows, port order: the address map) and how every bus is
connected (masters, crossbar or direct link, module names, port style).

  * Left: the system as one tree (top bus, its masters, every subsystem with its extra masters and
    its slaves), with a search field and an Add menu; right-click for the commands of an entry.
  * Centre: three views of the same system: the address map (memory strip and the editable
    address tree), the whole-system diagram and the selected bus with its pins.
  * Right: what is selected. A bus (the top bus or a subsystem): its addresses, its connection
    (Auto / Crossbar / Direct), crossbar settings, masters and slave ports. A slave: its address,
    how it is connected and where to edit its register map or HDL.

The top bar keeps only what concerns the whole system: import, export and the HDL. The editing
logic is that of the former Address Map Editor and Interconnect Configurator (tools/address_map.py,
tools/interconnect.py); this page lays their widgets out together and keeps the selection in step.
Other tools still ask for "addrmap" or "interconnect": both open this one.
"""

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QAction, QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QButtonGroup, QFormLayout, QFrame, QHBoxLayout, QHeaderView, QLineEdit, QMenu,
                               QPushButton, QScrollArea, QSplitter, QStackedWidget, QTabBar, QTreeWidget,
                               QTreeWidgetItem, QVBoxLayout, QWidget)

from axil_studio import theme, ui
from axil_studio.core import addrmap as A
from axil_studio.core import regmap_xlsx
from axil_studio.core.model import hex32
from axil_studio.dialogs import size_text
from axil_studio.i18n import tr
from axil_studio.tools.address_map import BRIDGE, AddressMapPage
from axil_studio.tools.base import ToolPage
from axil_studio.tools.interconnect import InterconnectPage

VIEWS = ("map", "system", "pins")
MODES = (("auto", tr("Auto")), ("xbar", tr("Crossbar")), ("direct", tr("Direct")))
NODE = Qt.ItemDataRole.UserRole          # ("bus", name) | ("inst", name) | ("master", bus, index)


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


def role_of(inst):
    return "bridge" if inst.bridge else "ext" if inst.external else "ip"


def dot(role, size=10):
    """A small square in a block role's colour (the same as in the diagram)."""
    t = theme.manager().tokens
    _, border, _ = theme.block_colors(role, t)
    pm = QPixmap(size * 2, size * 2)
    pm.setDevicePixelRatio(2)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(border))
    p.drawRoundedRect(QRectF(0.5, 0.5, size - 1, size - 1), 2.5, 2.5)
    p.end()
    return QIcon(pm)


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
        self.node = ("bus", "")
        self.am = _AddressMap(ctx, self)
        self.ic = _Interconnect(ctx, self)
        for page in (self.am, self.ic):
            page.hide()
        am, ic = self.am, self.ic
        am.regs_btn = QPushButton()               # the address map's own button state is not shown
        ic.view_cb.hide()                         # the view tabs choose system / pins

        # ---- top bar: only what concerns the whole system
        bar = self.header
        bar.add_right(ui.button(tr("Import…"), "folder", "ghost", ic.import_xbar,
                                tr("Take the selected interconnect's settings from an .xbar.json file (settings are kept in the project)")))
        self.export_btn = bar.add_right(ui.button(tr("Export"), "save", "ghost", None,
                                                  tr("Excel, C header, assembler include, .xbar.json, diagram")))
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
        split.addWidget(self._build_left())
        split.addWidget(self._build_centre())
        split.addWidget(self._build_right())
        split.setStretchFactor(0, 0)
        split.setStretchFactor(1, 1)
        split.setStretchFactor(2, 0)
        split.setSizes([320, 760, 400])
        self.body.addWidget(split, 1)

        self.issues = ui.IssueList(tr("No errors"))
        am.tree.itemSelectionChanged.connect(self._map_selected)
        ic.system.instClicked.connect(lambda n: self.select_node(("inst", n), "diagram"))
        ic.system.levelClicked.connect(lambda n: self.select_node(("bus", n), "diagram"))
        self.sync()

    # ================================================================ layout
    def _build_left(self):
        left = ui.Card(margins=12, spacing=8)
        head = QHBoxLayout()
        head.addWidget(ui.label(tr("SYSTEM"), "section"))
        self.count_lbl = ui.label("", "muted")
        head.addWidget(self.count_lbl)
        head.addStretch(1)
        self.add_btn = ui.button(tr("Add"), "plus", "ghost", None,
                                 tr("Add a slave, a subsystem or a master to the selected bus"))
        self.add_menu = QMenu(self.add_btn)
        self.add_menu.aboutToShow.connect(lambda: self._fill_add_menu(self.add_menu, True))
        self.add_btn.setMenu(self.add_menu)
        head.addWidget(self.add_btn)
        left.lay.addLayout(head)
        self.search = QLineEdit()
        self.search.setPlaceholderText(tr("Search name or address…"))
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._filter)
        left.lay.addWidget(self.search)
        self.tree = QTreeWidget()
        self.tree.setObjectName("SystemTree")
        self.tree.setHeaderHidden(True)
        self.tree.setColumnCount(3)
        self.tree.setIndentation(14)
        self.tree.setUniformRowHeights(True)
        h = self.tree.header()
        h.setStretchLastSection(False)
        h.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        h.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.tree.currentItemChanged.connect(self._tree_selected)
        self.tree.itemDoubleClicked.connect(self._tree_activated)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._tree_menu)
        left.lay.addWidget(self.tree, 1)
        left.lay.addWidget(ui.Divider())
        self.legend = RoleLegend()
        left.lay.addWidget(self.legend)
        left.setMinimumWidth(300)
        return left

    def _build_centre(self):
        am, ic = self.am, self.ic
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
        srow.addStretch(1)
        srow.addWidget(ui.button(tr("Sort by address"), None, "ghost", am.sort_slaves,
                                 tr("Order every bus (port numbers) by address")))
        srow.addWidget(ui.button("↑", None, "ghost", lambda: am.move(-1), tr("Move up in the bus")))
        srow.addWidget(ui.button("↓", None, "ghost", lambda: am.move(1), tr("Move down in the bus")))
        ml.addLayout(srow)
        self.stack.addWidget(mp)
        self.stack.addWidget(ic.dia_tab)
        centre.lay.addWidget(self.stack, 1)
        self.views.currentChanged.connect(self._view_changed)
        return centre

    def _build_right(self):
        am, ic = self.am, self.ic
        self.inspector = QStackedWidget()

        # ---- a bus: the top bus or a subsystem
        bus = QWidget()
        bl = QVBoxLayout(bus)
        bl.setContentsMargins(14, 12, 14, 12)
        bl.setSpacing(8)
        self.bus_title, self.bus_chip, self.bus_sub = self._head(bl)
        bl.addWidget(ui.label(tr("ADDRESS"), "section"))
        self.top_addr = QWidget()                 # the top bus: where automatic addresses start
        tf = QFormLayout(self.top_addr)
        tf.setContentsMargins(0, 0, 0, 0)
        tf.setHorizontalSpacing(12)
        tf.addRow(tr("Start address"), am.start_ed)
        tf.addRow(tr("Default window"), am.window_cb)
        bl.addWidget(self.top_addr)
        self.sub_addr = QWidget()                 # a subsystem: its window on the upper bus
        sf = QHBoxLayout(self.sub_addr)
        sf.setContentsMargins(0, 0, 0, 0)
        self.sub_addr_lbl = ui.label("", None, wrap=True)
        self.sub_addr_lbl.setProperty("mono", "true")
        sf.addWidget(self.sub_addr_lbl, 1)
        sf.addWidget(ui.button(tr("Edit…"), "edit", "ghost", lambda: am.edit_slave(self._bus()),
                               tr("Name, type, base, own window and size of the subsystem")))
        bl.addWidget(self.sub_addr)
        bl.addWidget(ui.Divider())
        bl.addWidget(ui.section(tr("CONNECTION"), tr("Auto: a crossbar only when the bus has more than one master or slave; with one of each the master is wired straight to the slave. Crossbar: always a crossbar (address decoding with decode errors, room for more ports). Direct: no crossbar; only with one master and one slave.")))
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
        bl.addLayout(mrow)
        self.conn_note = ui.label("", "muted", wrap=True)
        bl.addWidget(self.conn_note)
        form = QFormLayout()
        form.setHorizontalSpacing(12)
        form.setVerticalSpacing(8)
        form.addRow(tr("Module name"), ic.module_ed)
        form.addRow("Wrapper", ic.style_cb)
        bl.addLayout(form)
        bl.addWidget(ui.Divider())
        mh = QHBoxLayout()
        mh.addWidget(ui.label(tr("MASTERS"), "section"))
        mh.addStretch(1)
        mh.addWidget(ui.button(tr("Add master"), "plus", "ghost", ic.add_master, tr("New master on this bus")))
        bl.addLayout(mh)
        ic.master_tbl.setMinimumHeight(90)
        bl.addWidget(ic.master_tbl)
        bl.addWidget(ui.Divider())
        sh = QHBoxLayout()
        sh.addWidget(ui.label(tr("SLAVE PORTS"), "section"))
        sh.addStretch(1)
        self.add_slave_btn = ui.button(tr("Add slave"), "plus", "ghost", None,
                                       tr("Add a slave or a subsystem to this bus"))
        self.slave_menu = QMenu(self.add_slave_btn)
        self.slave_menu.aboutToShow.connect(lambda: self._fill_add_menu(self.slave_menu, False))
        self.add_slave_btn.setMenu(self.slave_menu)
        sh.addWidget(self.add_slave_btn)
        bl.addLayout(sh)
        bl.addWidget(ic.slave_note)
        ic.slave_tbl.setMinimumHeight(110)
        bl.addWidget(ic.slave_tbl, 1)
        self.inspector.addWidget(self._scroll(bus))

        # ---- a slave: an IP instance or an external slave
        sl = QWidget()
        ll = QVBoxLayout(sl)
        ll.setContentsMargins(14, 12, 14, 12)
        ll.setSpacing(8)
        self.sl_title, self.sl_chip, self.sl_sub = self._head(ll)
        ll.addWidget(ui.label(tr("ADDRESS"), "section"))
        af = QFormLayout()
        af.setHorizontalSpacing(12)
        self.sl_base, self.sl_size, self.sl_end = (ui.label("", None) for _ in range(3))
        for w in (self.sl_base, self.sl_size, self.sl_end):
            w.setProperty("mono", "true")
            w.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        af.addRow(tr("Base"), self.sl_base)
        af.addRow(tr("Size"), self.sl_size)
        af.addRow(tr("End"), self.sl_end)
        ll.addLayout(af)
        arow = QHBoxLayout()
        arow.addWidget(ui.button(tr("Edit address…"), "edit", "ghost", lambda: am.edit_slave(self._inst())))
        self.sl_lock = ui.button("", None, "ghost", lambda: self._inst() and am._toggle_lock(self._inst()))
        arow.addWidget(self.sl_lock)
        arow.addStretch(1)
        ll.addLayout(arow)
        ll.addWidget(ui.Divider())
        ll.addWidget(ui.label(tr("CONNECTION"), "section"))
        self.sl_conn = ui.label("", None, wrap=True)
        ll.addWidget(self.sl_conn)
        ll.addWidget(ui.Divider())
        ll.addWidget(ui.label(tr("OPEN IN"), "section"))
        self.sl_regs = ui.button(tr("Register Map Editor"), "regmap", "ghost", am.edit_regs,
                                 tr("Open the selected IP's register map in the Register Map Editor"))
        ll.addWidget(self.sl_regs)
        self.sl_hdl = ui.button(tr("HDL Generator"), "generator", "ghost", self._open_hdl,
                                tr("The block of this instance in the HDL Generator"))
        ll.addWidget(self.sl_hdl)
        ll.addStretch(1)
        ll.addWidget(ui.button(tr("Remove from the address map"), "trash", "danger",
                               lambda: am.delete_slave(self._inst())))
        self.inspector.addWidget(self._scroll(sl))

        right = ui.Card(margins=0, spacing=0)
        right.lay.addWidget(self.inspector)
        right.setMinimumWidth(380)
        return right

    @staticmethod
    def _head(lay):
        row = QHBoxLayout()
        title = ui.label("", "cardTitle")
        chip = ui.label("", "pill")
        row.addWidget(title)
        row.addWidget(chip)
        row.addStretch(1)
        lay.addLayout(row)
        sub = ui.label("", "muted", wrap=True)
        lay.addWidget(sub)
        return title, chip, sub

    @staticmethod
    def _scroll(w):
        s = QScrollArea()
        s.setWidget(w)
        s.setWidgetResizable(True)
        s.setFrameShape(QFrame.Shape.NoFrame)
        s.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        w.setMinimumWidth(0)
        return s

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

    def _where(self):
        b = self._bus()
        return tr(" (into {0})").format(b.name) if b is not None else tr(" (top bus)")

    def _fill_add_menu(self, m, with_master):
        """The Add menus: into the selected bus (the left panel's also offers a master)."""
        am, where = self.am, self._where()
        m.clear()
        m.addAction(tr("Slave from IP Library…") + where, am.add_ip)
        m.addAction(tr("External slave…") + where, am.add_external)
        m.addAction(BRIDGE + "…" + where, am.add_bridge)
        if with_master:
            m.addSeparator()
            m.addAction(tr("Master") + where, self.ic.add_master)

    def _tree_menu(self, pos):
        it = self.tree.itemAt(pos)
        if it is not None:
            self.tree.setCurrentItem(it)
        node = it.data(0, NODE) if it is not None else ("bus", "")
        if node[0] == "master":
            i = node[2]
            fixed = 0 if not node[1] else 1
            m = QMenu(self)
            m.addAction(tr("Rename master"), lambda: self.ic.rename_master(i)).setEnabled(i >= fixed)
            m.addAction(tr("Delete master"), lambda: self.ic.delete_master(i)).setEnabled(i >= fixed)
        else:
            inst = self._inst() if node[0] == "inst" else None
            m = self.am.entry_menu(inst, self)
            if inst is None or inst.bridge:
                m.addAction(tr("Add master") + self._where(), self.ic.add_master)
        m.exec(self.tree.viewport().mapToGlobal(pos))

    # ================================================================ other tools
    def open_tool(self, tool_id):
        if tool_id in ("addrmap", "interconnect", self.tool_id):
            return self.window()
        return super().open_tool(tool_id)

    def select_instance(self, name):
        """Show an entry of the address map (used by every tool that edits an address)."""
        self.show_view("map")
        if name:
            self.select_node(("inst", name))

    def select_level(self, name):
        """Select a bus ("" = the top bus)."""
        self.select_node(("bus", name or ""))

    def show_view(self, view):
        self.views.setCurrentIndex(VIEWS.index(view))

    def _open_hdl(self):
        inst = self._inst()
        w = self.open_tool("hdlgen")
        if w is not None and inst is not None and hasattr(w, "page"):
            w.page.select(inst.name)

    @property
    def proj(self):
        return self.ctx.project

    # ================================================================ selection
    def _inst(self):
        if self.node[0] != "inst":
            return None
        return self.proj.get_instance(self.node[1])

    def _bus(self):
        """The bus the selection belongs to (None = the top bus)."""
        if self.node[0] == "inst":
            inst = self._inst()
            if inst is None:
                return None
            return inst if inst.bridge else self.proj.parent_of(inst)
        name = self.node[1]
        b = self.proj.get_instance(name) if name else None
        return b if b is not None and b.bridge else None

    def select_node(self, node, source=None):
        if self._syncing:
            return
        self._syncing = True
        try:
            if node[0] == "inst" and self.proj.get_instance(node[1]) is None:
                node = ("bus", "")
            self.node = node
            b = self._bus()
            name = b.name if b is not None else ""
            if source != "map":
                inst = self._inst()
                if inst is not None:
                    self.am.select_instance(inst.name)
                elif b is not None:
                    self.am.select_instance(b.name)
                else:
                    self.am.tree.setCurrentItem(None)
                    self.am.tree.clearSelection()
            if self.ic.level_name != name:
                self.ic.select_level(name)          # redraws; sync() follows
            else:
                self.sync()
            if node[0] == "master":
                self.ic.master_tbl.selectRow(node[2])
        finally:
            self._syncing = False

    def _tree_selected(self, cur, _prev):
        if cur is not None and not self._syncing:
            self.select_node(cur.data(0, NODE), "tree")

    def _tree_activated(self, item, _col):
        node = item.data(0, NODE)
        if node[0] == "inst":
            self.am.edit_slave(self._inst())
        elif node[0] == "master":
            self.ic.rename_master(node[2])

    def _map_selected(self):
        if self._syncing or self.am._loading:
            return
        inst = self.am._sel_inst()
        if inst is not None:
            self.select_node(("inst", inst.name), "map")

    def _view_changed(self, k):
        if k == 0:
            self.stack.setCurrentIndex(0)
            return
        self.stack.setCurrentIndex(1)
        self.ic.view_cb.setCurrentIndex(0 if k == 1 else 1)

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

    # ================================================================ redraw
    def _fill_tree(self):
        proj = self.proj
        t = theme.manager().tokens
        mono = theme.mono_font()
        xcol, dcol, muted = QColor(theme.block_colors("xbar", t)[1]), QColor(t["ok_t"]), QColor(t["muted"])
        self.tree.blockSignals(True)
        self.tree.clear()
        found = {}

        def chip(it, bridge):
            if A.has_xbar(proj, bridge):
                it.setText(1, "xbar")
                it.setForeground(1, xcol)
                it.setToolTip(1, tr("Crossbar {0}").format(A.xbar_module(proj, bridge)))
            else:
                it.setText(1, tr("direct"))
                it.setForeground(1, dcol)
                it.setToolTip(1, tr("One master and one slave: wired straight, no crossbar"))
            f = it.font(1)
            f.setBold(True)
            it.setFont(1, f)

        def masters(parent, bridge):
            ms = A.xbar_masters(proj, bridge)
            bus = bridge.name if bridge else ""
            for i in range(0 if bridge is None else 1, len(ms)):
                it = QTreeWidgetItem([ms[i].name, "", f"M{i}"])
                it.setIcon(0, dot("master"))
                it.setData(0, NODE, ("master", bus, i))
                it.setForeground(2, muted)
                it.setFont(2, mono)
                it.setToolTip(0, tr("MASTER{0} · {1}").format(i, A.level_name(proj, bridge)))
                parent.addChild(it)
                found[("master", bus, i)] = it

        def level(parent, bridge):
            for inst in proj.level(bridge):
                it = QTreeWidgetItem([inst.name, "", hex32(inst.base)])
                it.setIcon(0, dot(role_of(inst)))
                it.setData(0, NODE, ("inst", inst.name))
                it.setFont(2, mono)
                it.setForeground(2, muted)
                parent.addChild(it)
                found[("inst", inst.name)] = it
                if inst.bridge:
                    f = it.font(0)
                    f.setBold(True)
                    it.setFont(0, f)
                    chip(it, inst)
                    masters(it, inst)
                    level(it, inst)
                it.setExpanded(True)

        top = QTreeWidgetItem([tr("Top bus"), "", ""])
        f = top.font(0)
        f.setBold(True)
        top.setFont(0, f)
        top.setData(0, NODE, ("bus", ""))
        chip(top, None)
        self.tree.addTopLevelItem(top)
        found[("bus", "")] = top
        masters(top, None)
        level(top, None)
        top.setExpanded(True)
        node = self.node
        if node[0] == "bus" and node[1]:
            node = ("inst", node[1])
        self.tree.setCurrentItem(found.get(node) or top)
        self.tree.blockSignals(False)
        self._filter(self.search.text())
        n = len(proj.all_instances()) + len(A.xbar_masters(proj, None))
        self.count_lbl.setText(tr("{0} blocks · {1} buses").format(n, len(A.levels(proj))))

    def _filter(self, text):
        text = text.strip().lower()

        def walk(it):
            hit = not text or any(text in it.text(c).lower() for c in (0, 2))
            child = False
            for k in range(it.childCount()):
                child = walk(it.child(k)) or child
            it.setHidden(not (hit or child))
            return hit or child
        for k in range(self.tree.topLevelItemCount()):
            walk(self.tree.topLevelItem(k))

    def _show_bus(self):
        proj = self.proj
        b = self._bus()
        xbar = A.has_xbar(proj, b)
        self.bus_title.setText(A.level_name(proj, b))
        self.bus_chip.setText(tr("crossbar") if xbar else tr("direct"))
        self.bus_chip.setProperty("state", "accent" if xbar else "ok")
        theme.repolish(self.bus_chip)
        nm, ns = len(A.xbar_masters(proj, b)), len(proj.level(b))
        if b is None:
            self.bus_sub.setText(tr("{0} masters · {1} slaves · {2}").format(
                nm, ns, A.xbar_module(proj, None) if xbar else tr("no crossbar")))
        else:
            kind = tr("Command sequencer (cmd_seq)") if b.sequencer else BRIDGE
            self.bus_sub.setText(tr("{0} · slave of {1} · {2} masters · {3} slaves").format(
                kind, A.level_name(proj, proj.parent_of(b)), nm, ns))
            w = A.window_of(proj, b)
            self.sub_addr_lbl.setText(f"{hex32(b.base)} – {hex32(b.base + w - 1)}  ·  {size_text(w)}"
                                      + (tr("\nown window {0}").format(size_text(b.self_window)) if b.self_window else ""))
        self.top_addr.setVisible(b is None)
        self.sub_addr.setVisible(b is not None)
        mode = A.connect_mode(proj, b)
        needs = A.needs_xbar(proj, b)
        self.mode_btns[mode].setChecked(True)
        self.mode_btns["direct"].setEnabled(not needs or mode == "direct")
        self.mode_btns["direct"].setToolTip("" if not needs else tr("A direct link needs one master and one slave"))
        items = proj.level(b)
        slave = items[0].name if items else "—"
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

    def _show_slave(self, inst):
        proj = self.proj
        ip = proj.get_ip(inst.ip) if inst.ip else None
        self.sl_title.setText(inst.name)
        if inst.external:
            self.sl_chip.setText(tr("external"))
            self.sl_sub.setText(tr("External slave · {0} used").format(size_text(inst.span)))
        else:
            self.sl_chip.setText(ip.version if ip is not None and ip.version else "IP")
            self.sl_sub.setText(tr("Slave IP · {0} · {1} registers").format(inst.ip, len(ip.registers)) if ip is not None
                                else tr("{0} (not in the project)").format(inst.ip))
        self.sl_chip.setProperty("state", "accent")
        theme.repolish(self.sl_chip)
        w = A.window_of(proj, inst)
        self.sl_base.setText(hex32(inst.base) + "   " + (tr("fixed") if inst.fixed else tr("automatic")))
        self.sl_size.setText(size_text(w) + ("" if inst.window else "   " + tr("default")))
        self.sl_end.setText(hex32(inst.base + w - 1))
        self.sl_lock.setText(tr("Make the address automatic") if inst.fixed else tr("Lock the address"))
        parent = proj.parent_of(inst)
        j = proj.level(parent).index(inst)
        if A.has_xbar(proj, parent):
            ms = ", ".join(f"M{i} {m.name}" for i, m in enumerate(A.xbar_masters(proj, parent)))
            self.sl_conn.setText(tr("Port S{0} of the {1} crossbar ({2}) · reached by {3}").format(
                j, A.level_name(proj, parent), A.xbar_module(proj, parent), ms))
        else:
            m = A.xbar_masters(proj, parent)
            self.sl_conn.setText(tr("Direct link: {0} is wired straight to it (no crossbar on {1})").format(
                m[0].name if m else "—", A.level_name(proj, parent)))
        self.sl_regs.setEnabled(ip is not None)
        self.sl_hdl.setEnabled(not inst.external)

    def sync(self):
        """After either half redrew: the system tree, the inspector, the problems."""
        if not hasattr(self, "inspector"):
            return
        proj = self.proj
        if self.node[0] == "inst" and proj.get_instance(self.node[1]) is None:
            self.node = ("bus", "")
        self._fill_tree()
        inst = self._inst()
        if inst is not None and not inst.bridge:
            self._show_slave(inst)
            self.inspector.setCurrentIndex(1)
        else:
            self._show_bus()
            self.inspector.setCurrentIndex(0)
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
        self.node = ("bus", "")
        self.sync()

    def on_theme(self):
        self.issues.retint()
        self.legend.update()
        self.sync()
