"""System Builder: the address map and the interconnect of the project in one tool.

One window for everything about the system's buses: which IP instances, external slaves and
subsystems sit where (base addresses, windows, port order: the address map) and how every bus is
connected (masters, crossbar or direct link, module names, port style).

  * Left: the system as one tree under the project: every block under the block that drives it, on
    an elbow line in the colour of the connection (orange: interconnect, green: direct link); the knot
    under the driving block is the connection: click it to set its type. A search field, an Add
    menu, right-click. The diagram's link badges open the same menu.
  * Centre: three views of the same system: the address map (memory strip and the editable
    address tree), the whole-system diagram and the selected connection with its pins.
  * Right: what is selected. The project: where automatic addresses start. A connection: its type
    (Auto / Crossbar / Direct), interconnect settings, masters and slaves. A bridge (a subsystem in
    the address map): its window and both of its sides. A slave: its address, how it is reached and
    where to edit its register map or HDL.

The top bar keeps only what concerns the whole system: import, export and the HDL. The editing
logic is that of the former Address Map Editor and Interconnect Configurator (tools/address_map.py,
tools/interconnect.py); this page lays their widgets out together and keeps the selection in step.
Other tools still ask for "addrmap" or "interconnect": both open this one.
"""

from PySide6.QtCore import QPoint, QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QAction, QColor, QFont, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (QButtonGroup, QComboBox, QFormLayout, QInputDialog, QMessageBox, QFrame, QHBoxLayout, QHeaderView, QLineEdit, QMenu,
                               QPushButton, QScrollArea, QSplitter, QStackedWidget, QStyle, QStyledItemDelegate, QTabBar, QTreeWidget,
                               QToolTip, QTreeWidgetItem, QVBoxLayout, QWidget)

from axil_studio import icons, theme, ui
from axil_studio.core import addrmap as A
from axil_studio.core import regmap_xlsx
from axil_studio.core.model import hex32
from axil_studio.dialogs import size_text
from axil_studio.i18n import tr
from axil_studio.tools.address_map import BRIDGE, AddressMapPage
from axil_studio.tools.base import ToolPage
from axil_studio.tools.interconnect import InterconnectPage

VIEWS = ("map", "system", "pins")
MODES = (("auto", tr("Auto")), ("xbar", tr("Interconnect")), ("direct", tr("Direct link")))
NODE = Qt.ItemDataRole.UserRole          # ("proj",) | ("conn", bridge) | ("inst", name) | ("master", bridge, index)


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


def dot(role, size=10, alpha=1.0):
    """A small square in a block role's colour (the same as in the diagram); paler with alpha < 1."""
    t = theme.manager().tokens
    _, border, _ = theme.block_colors(role, t)
    pm = QPixmap(size * 2, size * 2)
    pm.setDevicePixelRatio(2)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    c = QColor(border)
    c.setAlphaF(alpha)
    p.setBrush(c)
    p.drawRoundedRect(QRectF(0.5, 0.5, size - 1, size - 1), 2.5, 2.5)
    p.end()
    return QIcon(pm)


def blank(size=10):
    """No mark: the row paints its own (keeps the text where the other rows have it)."""
    pm = QPixmap(size * 2, size * 2)
    pm.setDevicePixelRatio(2)
    pm.fill(Qt.GlobalColor.transparent)
    return QIcon(pm)


CONN = Qt.ItemDataRole.UserRole + 1      # on the block that drives a connection: (bridge name, has a crossbar)
KNOT = Qt.ItemDataRole.UserRole + 2      # on a connection's own row (several masters): (bridge name, has a crossbar)
JOIN = Qt.ItemDataRole.UserRole + 3      # on a master that joins the connection of the block above it
REF = Qt.ItemDataRole.UserRole + 4       # on a row that repeats a block shown elsewhere (another master, a shared slave)
CHEV = 18                                # room left of a row's icon for its open / close arrow


class _JoinDelegate(QStyledItemDelegate):
    """Draws a master that joins the connection of the block above it one level to the left, in
    line with that block: the masters of a connection stand in one column."""

    def paint(self, painter, option, index):
        if index.column() == 0:
            dx = CHEV - (self.parent().indentation() if index.data(JOIN) else 0)
            r = option.rect
            state = option.state
            if dx > 0 and state & (QStyle.StateFlag.State_Selected | QStyle.StateFlag.State_MouseOver):
                t = theme.manager().tokens            # the room for the arrow takes the row's colour too
                painter.fillRect(r.adjusted(0, 0, dx - r.width(), 0),
                                 QColor(t["selection"] if state & QStyle.StateFlag.State_Selected else t["hover"]))
            option.rect = r.adjusted(dx, 0, 0, 0)
        super().paint(painter, option, index)


class SystemTree(QTreeWidget):
    """The system tree: every block hangs from the block that drives it on a line that starts at
    that block and ends at the child (no guides past the last child). The line has the colour of
    the connection: orange for an interconnect, green for a direct link; a small knot under the
    driving block, on a row of its own (the interconnect mark and its name, or → direct link), is
    the connection itself: click it to set its type. Other masters of the connection hang above it
    and merge into the first one's line; the slaves fan out below it."""

    linkClicked = Signal(str, QPoint)
    emptyClicked = Signal()
    ICON_X = 11 + CHEV                    # icon centre from the left of the cell
    LINE_DX = 11                          # a block's own line runs this far right of its icon centre

    def __init__(self):
        super().__init__()
        self.link_sel = None
        self.collapsed = set()            # NODEs of the rows closed with their arrow
        self.setRootIsDecorated(False)
        self.setExpandsOnDoubleClick(False)
        self.setMouseTracking(True)
        self.setItemDelegate(_JoinDelegate(self))

    def drawBranches(self, painter, rect, index):
        pass                              # the connectors are drawn by drawRow

    def _c(self, it):
        """Centre of the item's icon."""
        return self.visualItemRect(it).left() + self.ICON_X - (self.indentation() if it.data(0, JOIN) else 0)

    def _x(self, it):
        """The line of the connection `it` drives: just right of its icon, so it never crosses one."""
        return self._c(it) + self.LINE_DX

    def _color(self, owner, t):
        if owner is None or owner.data(0, CONN) is None:
            return QColor(theme.mix(t["border"], t["muted"], 0.35))
        return QColor(theme.block_colors("xbar", t)[1] if owner.data(0, CONN)[1] else t["success"])

    @staticmethod
    def _opens(it):
        """True when a row has an arrow: a master or a bridge with rows under it."""
        return it.childCount() > 0 and not it.data(0, JOIN) and it.data(0, KNOT) is None

    @staticmethod
    def _shown(it):
        return [it.child(k) for k in range(it.childCount()) if not it.child(k).isHidden()]

    def _knots(self):
        """(centre, bridge name, has a crossbar) of every visible connection knot."""
        out = []

        def walk(it):
            c = it.data(0, KNOT)
            if c is not None and it.parent() is not None:
                r = self.visualItemRect(it)
                if r.isValid():
                    out.append((QPointF(self._x(it.parent()), r.center().y()), c[0], c[1]))
            if it.isExpanded():               # rows of a closed block are not on screen
                for ch in self._shown(it):
                    walk(ch)
        for k in range(self.topLevelItemCount()):
            walk(self.topLevelItem(k))
        return out

    def drawRow(self, painter, option, index):
        super().drawRow(painter, option, index)
        it = self.itemFromIndex(index)
        if it is None:
            return
        t = theme.manager().tokens
        p = painter
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        R = QRectF(option.rect)
        cy = R.center().y()
        x = self._x(it)

        def pen(owner, w=1.5):
            p.setPen(QPen(self._color(owner, t), w))
            p.setBrush(Qt.BrushStyle.NoBrush)

        parent = it.parent()

        if parent is not None and it.data(0, KNOT) is not None:   # the masters' line runs into the knot
            px = self._x(parent)
            pen(parent)
            p.drawLine(QPointF(px, R.top()), QPointF(px, cy))
        elif parent is not None and it.data(0, JOIN):   # another master: it feeds the first one's line
            pen(parent)
            path = QPainterPath(QPointF(self._c(it) + 5, cy))
            path.lineTo(x - 4, cy)
            path.quadTo(x, cy, x, cy - 4)
            path.lineTo(x, R.top())
            p.drawPath(path)
        elif parent is not None:          # the elbow from the parent's icon to this one
            px = self._x(parent)
            pen(parent)
            path = QPainterPath(QPointF(px, R.top()))
            path.lineTo(px, cy - 5)
            path.quadTo(px, cy, px + 5, cy)
            path.lineTo(self._c(it) - (19 if self._opens(it) else 6), cy)
            p.drawPath(path)
        n, q = it, parent                 # lines of the ancestors that run on past this row
        while q is not None:
            sibs = self._shown(q)
            if n in sibs and sibs.index(n) < len(sibs) - 1:
                qx = self._x(q)
                pen(q)
                y0 = R.top() if n is not it else cy
                p.drawLine(QPointF(qx, y0), QPointF(qx, R.bottom() + 1))
            n, q = q, q.parent()
        if self._shown(it) and it.isExpanded() and not it.data(0, KNOT):   # it drives the rows below
            pen(it)
            if parent is None:            # the project: down from under its icon
                p.drawLine(QPointF(x, cy + 9), QPointF(x, R.bottom() + 1))
            else:                         # a block: out of its icon's right side, then down
                path = QPainterPath(QPointF(self._c(it) + 5, cy))
                path.lineTo(x - 4, cy)
                path.quadTo(x, cy, x, cy + 4)
                path.lineTo(x, R.bottom() + 1)
                p.drawPath(path)
        if self._opens(it):               # the open / close arrow left of the icon
            ax = self._c(it) - 12
            p.setPen(QPen(QColor(t["muted"]), 1.4))
            if it.isExpanded():
                p.drawLine(QPointF(ax - 3, cy - 1.5), QPointF(ax, cy + 1.5))
                p.drawLine(QPointF(ax, cy + 1.5), QPointF(ax + 3, cy - 1.5))
            else:
                p.drawLine(QPointF(ax - 1.5, cy - 3), QPointF(ax + 1.5, cy))
                p.drawLine(QPointF(ax + 1.5, cy), QPointF(ax - 1.5, cy + 3))
        if it.data(0, REF) in ("bridge", "master"):   # another master of the connection: a hollow mark
            c = QPointF(self._c(it), cy)
            p.setPen(QPen(QColor(theme.block_colors(it.data(0, REF), t)[1]), 1.6))
            p.setBrush(QColor(t["surface"]))
            p.drawRoundedRect(QRectF(c.x() - 5.5, c.y() - 5.5, 11, 11), 2.5, 2.5)
        for c, name, xbar in self._knots():
            if R.adjusted(0, -9, 0, 9).contains(c):
                self._knot(p, t, c, name, xbar)
        p.restore()

    def _knot(self, p, t, c, name, xbar):
        color = QColor(theme.block_colors("xbar", t)[1] if xbar else t["success"])
        if name == self.link_sel:
            p.setPen(QPen(QColor(t["accent"]), 2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(c, 11.5 if xbar else 10, 11.5 if xbar else 10)
        p.setPen(QPen(color, 1.5))
        p.setBrush(QColor(t["surface"]))
        if xbar:                          # the interconnect mark: every input to every output
            p.drawEllipse(c, 8.5, 8.5)
            icons.paint(p, "interconnect", QRectF(c.x() - 6, c.y() - 6, 12, 12), color.name(), 2.2)
            return
        p.drawEllipse(c, 7, 7)
        f = QFont(self.font())
        f.setPixelSize(10)
        f.setBold(True)
        p.setFont(f)
        p.drawText(QRectF(c.x() - 7, c.y() - 7.5, 14, 14), Qt.AlignmentFlag.AlignCenter, "→")

    def _knot_at(self, pos):
        for c, name, xbar in self._knots():
            if (QPointF(pos) - c).manhattanLength() <= 11:
                return name, xbar
        return None

    def mousePressEvent(self, ev):
        pos = ev.position().toPoint()
        k = self._knot_at(pos)
        if k is not None and ev.button() == Qt.MouseButton.LeftButton:
            self.linkClicked.emit(k[0], ev.globalPosition().toPoint())
            return
        it = self.itemAt(pos)
        if it is not None and self._opens(it) and abs(pos.x() - (self._c(it) - 12)) <= 8 \
                and ev.button() == Qt.MouseButton.LeftButton:
            self.toggle(it)
            return
        if it is None and ev.button() == Qt.MouseButton.LeftButton:
            self.emptyClicked.emit()
            return
        super().mousePressEvent(ev)

    def toggle(self, it):
        """Open or close a master's or a bridge's rows (kept when the tree is filled again)."""
        it.setExpanded(not it.isExpanded())
        node = it.data(0, NODE)
        if it.isExpanded():
            self.collapsed.discard(node)
        else:
            self.collapsed.add(node)
        self.viewport().update()

    def mouseMoveEvent(self, ev):
        k = self._knot_at(ev.position().toPoint())
        if k is not None:
            self.viewport().setCursor(Qt.CursorShape.PointingHandCursor)
            QToolTip.showText(ev.globalPosition().toPoint(),
                              (tr("Interconnect") if k[1] else tr("Direct link")) + "\n"
                              + tr("Click: change the connection type"), self)
        else:
            self.viewport().unsetCursor()
        super().mouseMoveEvent(ev)


class RoleLegend(QWidget):
    """One swatch per block role, in the diagram's colours."""

    ROLES = (("master", tr("Master")), ("bridge", tr("Sequencer / bridge")), ("ip", tr("Slave IP")),
             ("ext", tr("External slave")), ("xbar", tr("Interconnect")))
    REF_TEXT = tr("Another master of the same interconnect")

    def sizeHint(self):
        return QSize(220, 22 * ((len(self.ROLES) + 1) // 2 + 1) + 4)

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
        y = ((len(self.ROLES) + 1) // 2) * 22 + 4            # the "↗" rows of the tree
        p.setPen(QColor(t["muted"]))
        p.drawText(QRectF(1, y, 16, 18), Qt.AlignmentFlag.AlignCenter, "↗")
        p.setPen(QColor(t["text"]))
        p.drawText(QRectF(24, y, self.width() - 26, 18), Qt.AlignmentFlag.AlignVCenter, self.REF_TEXT)


class SystemBuilderPage(ToolPage):
    tool_id = "system"
    title = "System Builder"
    short_title = "System Builder"
    subtitle = tr("The whole system in one place: masters, slaves and bridges, their addresses and the connections between them.")
    description = tr("Address map and connections together: IP instances, external slaves and bridges (subsystems in the address map) with automatic or fixed base addresses and windows; every connection from its masters to its slaves (an interconnect where one is needed, otherwise a direct link); overlap checks; whole-system and pin diagrams (PDF, draw.io); Excel, C header and assembler include exports. The HDL Generator writes the interconnects.")
    icon_name = "system"
    hub_text = tr("Addresses, blocks and connections")

    def __init__(self, ctx, parent=None):
        super().__init__(ctx, parent)
        self._syncing = False
        self.node = ("proj",)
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
            tr("The interconnect wrappers are made and exported by the HDL Generator")))

        split = QSplitter(Qt.Orientation.Horizontal)
        split.setChildrenCollapsible(False)
        split.addWidget(self._build_left())
        split.addWidget(self._build_centre())
        split.addWidget(self._build_right())
        split.setStretchFactor(0, 0)
        split.setStretchFactor(1, 1)
        split.setStretchFactor(2, 0)
        split.setSizes([420, 680, 380])
        self.body.addWidget(split, 1)

        self.issues = ui.IssueList(tr("No errors"))
        am.tree.itemSelectionChanged.connect(self._map_selected)
        ic.system.instClicked.connect(lambda n: self.select_node(("inst", n), "diagram"))
        ic.system.levelClicked.connect(lambda n: self.select_node(("conn", n), "diagram"))
        ic.system.linkClicked.connect(self.link_menu)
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
                                 tr("Add a slave, a bridge or a master to the selected connection"))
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
        self.tree = SystemTree()
        self.tree.setObjectName("SystemTree")
        self.tree.setHeaderHidden(True)
        self.tree.setColumnCount(3)
        self.tree.setIndentation(34)
        self.tree.setUniformRowHeights(True)
        h = self.tree.header()
        h.setStretchLastSection(False)
        h.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        h.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.tree.currentItemChanged.connect(self._tree_selected)
        self.tree.itemDoubleClicked.connect(self._tree_activated)
        self.tree.itemClicked.connect(self._tree_clicked)
        self.tree.linkClicked.connect(self.link_menu)
        self.tree.emptyClicked.connect(lambda: self.select_node(("proj",), "tree"))
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._tree_menu)
        left.lay.addWidget(self.tree, 1)
        left.lay.addWidget(ui.Divider())
        self.legend = RoleLegend()
        left.lay.addWidget(self.legend)
        left.setMinimumWidth(380)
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
        self.views.setTabToolTip(1, tr("The whole system: every interconnect and direct link; M marks the master end of a link, S the slave end"))
        self.views.setTabToolTip(2, tr("The selected interconnect with the pins of the generated HDL"))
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

        # ---- a connection: the link from a master (or a bridge) to its slaves
        bus = QWidget()
        bl = QVBoxLayout(bus)
        bl.setContentsMargins(14, 12, 14, 12)
        bl.setSpacing(8)
        self.bus_title, self.bus_chip, self.bus_sub = self._head(bl)
        bl.addWidget(ui.section(tr("CONNECTION TYPE"), tr("Auto: an interconnect (crossbar) when the connection has more than one master or slave; with one of each the master is wired straight to the slave (at the top level only when that slave decodes the whole address itself, as a command sequencer does, so a wrong address still gets a decode error). Crossbar: always an interconnect (room for more ports). Direct: no interconnect; only with one master and one slave.")))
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
        self.xbar_form = QWidget()
        form = QFormLayout(self.xbar_form)
        form.setContentsMargins(0, 0, 0, 0)
        form.setHorizontalSpacing(12)
        form.setVerticalSpacing(8)
        form.addRow(tr("Module name"), ic.module_ed)
        form.addRow("Wrapper", ic.style_cb)
        bl.addWidget(self.xbar_form)
        bl.addWidget(ui.Divider())
        mh = QHBoxLayout()
        mh.addWidget(ui.label(tr("MASTERS"), "section"))
        mh.addStretch(1)
        mh.addWidget(ui.button(tr("Add master"), "plus", "ghost", ic.add_master, tr("New master on this connection")))
        bl.addLayout(mh)
        ic.master_tbl.setMinimumHeight(90)
        bl.addWidget(ic.master_tbl)
        bl.addWidget(ui.Divider())
        sh = QHBoxLayout()
        sh.addWidget(ui.label(tr("SLAVES"), "section"))
        sh.addStretch(1)
        self.add_slave_btn = ui.button(tr("Add slave"), "plus", "ghost", None,
                                       tr("Add a slave or a bridge to this connection"))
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

        # ---- the project: where automatic addresses start
        pj = QWidget()
        pl = QVBoxLayout(pj)
        pl.setContentsMargins(14, 12, 14, 12)
        pl.setSpacing(8)
        self.pj_title, self.pj_chip, self.pj_sub = self._head(pl)
        pl.addWidget(ui.label(tr("ADDRESS"), "section"))
        tf = QFormLayout()
        tf.setHorizontalSpacing(12)
        tf.addRow(tr("Start address"), am.start_ed)
        tf.addRow(tr("Default window"), am.window_cb)
        pl.addLayout(tf)
        pl.addWidget(ui.Divider())
        pl.addWidget(ui.label(tr("CONNECTIONS"), "section"))
        self.pj_conns = ui.label("", None, wrap=True)
        pl.addWidget(self.pj_conns)
        pl.addStretch(1)
        self.inspector.addWidget(self._scroll(pj))

        # ---- a bridge (in the address map: a subsystem)
        br = QWidget()
        rl = QVBoxLayout(br)
        rl.setContentsMargins(14, 12, 14, 12)
        rl.setSpacing(8)
        self.br_title, self.br_chip, self.br_sub = self._head(rl)
        rl.addWidget(ui.label(tr("ADDRESS"), "section"))
        self.br_addr = ui.label("", None, wrap=True)
        self.br_addr.setProperty("mono", "true")
        self.br_addr.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        rl.addWidget(self.br_addr)
        rl.addWidget(ui.button(tr("Edit…"), "edit", "ghost", lambda: am.edit_slave(self._inst()),
                               tr("Name, type, base, own window and size of the subsystem")), 0, Qt.AlignmentFlag.AlignLeft)
        rl.addWidget(ui.Divider())
        rl.addWidget(ui.label(tr("CONNECTIONS"), "section"))
        self.br_conn = ui.label("", None, wrap=True)
        rl.addWidget(self.br_conn)
        self.br_own = ui.button("", "interconnect", "ghost", self._select_own_conn,
                                tr("The connection this bridge drives: type, masters and slaves"))
        rl.addWidget(self.br_own, 0, Qt.AlignmentFlag.AlignLeft)
        self.br_drives_row = QWidget()
        dl = QFormLayout(self.br_drives_row)
        dl.setContentsMargins(0, 4, 0, 0)
        dl.setHorizontalSpacing(12)
        self.br_drives = QComboBox()
        self.br_drives.setToolTip(tr("A command sequencer drives its own subsystem, or, holding no slaves, another "
                                     "subsystem's interconnect as one more master of it (a subsystem beside it or below it)"))
        self.br_drives.activated.connect(self._set_drives)
        dl.addRow(tr("Drives"), self.br_drives)
        rl.addWidget(self.br_drives_row)
        rl.addWidget(ui.Divider())
        rl.addWidget(ui.label(tr("OPEN IN"), "section"))
        self.br_hdl = ui.button(tr("HDL Generator"), "generator", "ghost", self._open_hdl,
                                tr("The block of this bridge in the HDL Generator"))
        rl.addWidget(self.br_hdl)
        rl.addStretch(1)
        rl.addWidget(ui.button(tr("Remove from the address map"), "trash", "danger",
                               lambda: am.delete_slave(self._inst())))
        self.inspector.addWidget(self._scroll(br))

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
                           (tr("Add bridge (subsystem)…"), am.add_bridge), (tr("Add master"), ic.add_master),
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
        return tr(" (into {0})").format(b.name) if b is not None else tr(" (top level)")

    def _fill_add_menu(self, m, with_master):
        """The Add menus: into the selected bridge (or the top level); the left panel's also offers a master."""
        am, where = self.am, self._where()
        m.clear()
        m.addAction(tr("Slave from IP Library…") + where, am.add_ip)
        m.addAction(tr("External slave…") + where, am.add_external)
        m.addAction(tr("Bridge (subsystem)…") + where, am.add_bridge)
        m.addAction(tr("Command sequencer that drives a subsystem…") + where, self.add_driver)
        if with_master:
            m.addSeparator()
            m.addAction(tr("Master") + where, self.ic.add_master)

    def add_driver(self):
        """A command sequencer with no slaves of its own, on the selected bus, that is one more master
        of a subsystem's interconnect (a subsystem beside it or below it)."""
        proj = self.proj
        bus = self._bus()
        if bus is not None and bus.drives:
            bus = proj.parent_of(bus)
        seq = A.IPInstance(A.unique_name(proj, "SEQ"), bridge=True, kind="cmd_seq",
                           xbar={"module": "", "masters": []})
        proj.level(bus).append(seq)
        targets = [b.name for b in A.drive_targets(proj, seq)]
        proj.level(bus).remove(seq)
        if not targets:
            QMessageBox.information(self, self.title, tr("There is no subsystem here for a sequencer to drive: it drives a "
                                                         "subsystem beside it or below it. Add a subsystem first."))
            return
        name, ok = QInputDialog.getItem(self, tr("Command sequencer"), tr("{0} drives:").format(seq.name), targets, 0, False)
        if not ok:
            return
        seq.drives = name

        def apply():
            proj.level(bus).append(seq)
            from axil_studio.core import cmdseq
            seq.self_window = cmdseq.OWN_WINDOW
        if self.am._guarded(apply, seq.name) is not False:
            self.select_node(("inst", seq.name))

    def _set_drives(self, _k):
        inst = self._inst()
        if inst is None or not inst.sequencer:
            return
        name = self.br_drives.currentData() or ""
        if name == inst.drives:
            return

        def apply():
            inst.drives = name
        self.am._guarded(apply, inst.name)

    def _tree_menu(self, pos):
        it = self.tree.itemAt(pos)
        if it is not None:
            self.tree.setCurrentItem(it)
        node = it.data(0, NODE) if it is not None else ("proj",)
        conn = it.data(0, CONN) if it is not None else None
        if node[0] == "master":
            i = node[2]
            fixed = self.ic._fixed()
            m = QMenu(self)
            m.addAction(tr("Rename master"), lambda: self.ic.rename_master(i)).setEnabled(i >= fixed)
            m.addAction(tr("Delete master"), lambda: self.ic.delete_master(i)).setEnabled(i >= fixed)
            if conn is not None:
                m.addSeparator()
                m.addAction(tr("Connection…"), lambda: self.link_menu(conn[0], self.tree.viewport().mapToGlobal(pos)))
        elif node[0] == "conn":
            m = QMenu(self)
            for key, text in MODES:
                a = m.addAction(text, lambda key=key: self.set_connection(key))
                a.setCheckable(True)
                a.setChecked(A.connect_mode(self.proj, self._bus()) == key)
            m.addSeparator()
            self._fill_add_menu(m.addMenu(tr("Add")), True)
        else:
            inst = self._inst() if node[0] == "inst" else None
            m = self.am.entry_menu(inst, self)
            if inst is None or inst.bridge:
                m.addAction(tr("Add master") + self._where(), self.ic.add_master)
            if conn is not None:
                m.addAction(tr("Connection…"), lambda: self.link_menu(conn[0], self.tree.viewport().mapToGlobal(pos)))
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
        """Select the connection a bridge drives ("" = the top-level one)."""
        self.select_node(("conn", name or ""))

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
        """The bridge the selection belongs to: what is added goes into it (None = the top level)."""
        kind = self.node[0]
        if kind == "inst":
            inst = self._inst()
            if inst is None:
                return None
            return inst if inst.bridge else self.proj.parent_of(inst)
        if kind == "proj":
            return None
        name = self.node[1]
        b = self.proj.get_instance(name) if name else None
        return b if b is not None and b.bridge else None

    def _select_own_conn(self):
        inst = self._inst()
        if inst is not None and inst.bridge:
            target = A.driven(self.proj, inst) if not inst.children else None
            self.select_node(("conn", (target or inst).name))

    def select_node(self, node, source=None):
        if self._syncing:
            return
        self._syncing = True
        try:
            if node[0] == "inst" and self.proj.get_instance(node[1]) is None:
                node = ("proj",)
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

    def _tree_clicked(self, item, _col):
        """A click on the row that is already current (after its connection was picked) selects the block."""
        node = item.data(0, NODE)
        if node != self.node and not self._syncing:
            self.select_node(node, "tree")

    def link_menu(self, bus, gpos):
        """The connection's quick menu, from its knot in the tree or its badge in the diagram."""
        self.select_node(("conn", bus))
        self.build_link_menu().exec(gpos)

    def build_link_menu(self):
        """Auto / Interconnect / Direct link for the selected connection, and what to add to it."""
        proj = self.proj
        b = self._bus()
        mode = A.connect_mode(proj, b)
        needs = A.needs_xbar(proj, b)
        m = QMenu(self)
        m.addSection(self.conn_name(b))
        texts = {"auto": tr("Auto: by the slaves"), "xbar": tr("Interconnect"), "direct": tr("Direct link")}
        for key, _ in MODES:
            text = texts[key]
            if key == "direct" and needs and mode != "direct":
                text += "  " + tr("({0} slaves need an interconnect)").format(len(proj.level(b))) \
                    if len(proj.level(b)) > 1 else "  " + tr("(more masters need an interconnect)")
            a = m.addAction(text, lambda key=key: self.set_connection(key))
            a.setCheckable(True)
            a.setChecked(mode == key)
            a.setEnabled(not (key == "direct" and needs and mode != "direct"))
        m.addSeparator()
        self._fill_add_menu(m.addMenu(tr("Add to this connection")), True)
        return m

    def _tree_activated(self, item, _col):
        node = item.data(0, NODE)
        if node[0] == "inst":
            self.am.edit_slave(self._inst())
        elif node[0] == "master":
            self.ic.rename_master(node[2])
        elif node[0] == "proj":
            self.am.start_ed.setFocus()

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
    def conn_name(self, bridge):
        """A connection is named by what it is: the interconnect's module, or "master → slave"."""
        proj = self.proj
        if A.has_xbar(proj, bridge):
            return A.xbar_module(proj, bridge)
        ms = A.xbar_masters(proj, bridge)
        items = proj.level(bridge)
        return f"{ms[0].name if ms else '—'} → {items[0].name if items else '—'}"

    def _fill_tree(self):
        """Every master opens the tree it drives: the project on top, under it the main bus's first master (the other
        top masters join its line), each bridge under the block that drives it with its slaves under
        it; the connection between them is the coloured line and its knot, not a row of its own.
        A connection with more masters names the others under the block that drives it (↗, "also
        drives this"); a command sequencer that drives another subsystem's interconnect opens that
        interconnect, with its slaves greyed (they are shown in their own place too)."""
        proj = self.proj
        t = theme.manager().tokens
        mono = theme.mono_font()
        muted = QColor(t["muted"])
        self.tree.blockSignals(True)
        self.tree.clear()
        found = {}
        rows = []

        def knot(it, bridge, shared=False):
            """The connection of `bridge` (None = the main bus), driven by `it`: a row of its own
            under it, after the other masters and before the slaves."""
            bus = bridge.name if bridge else ""
            xbar = A.has_xbar(proj, bridge)
            it.setData(0, CONN, (bus, xbar))
            ns = len(proj.level(bridge))
            nm = len(A.xbar_masters(proj, bridge))
            label = f"{A.xbar_module(proj, bridge)} · {nm}×{ns}" if xbar else tr("direct link")
            k = QTreeWidgetItem([" " + label, "", tr("shared ↗") if shared else ""])
            k.setData(0, NODE, ("conn", bus))
            k.setData(0, KNOT, (bus, xbar))
            k.setForeground(0, QColor(theme.block_colors("xbar", t)[2] if xbar else t["ok_t"]))
            kf = QFont(mono)
            kf.setBold(True)
            kf.setPixelSize(11)
            k.setFont(0, kf)
            k.setToolTip(0, (tr("Interconnect") if xbar else tr("Direct link")) + "\n"
                         + (tr("Shared: {0} is its MASTER0, this sequencer another master").format(bus) + "\n" if shared else "")
                         + tr("Click: change the connection type"))
            it.addChild(k)
            rows.append(k)
            if shared:
                k.setForeground(2, muted)
                ff = QFont(self.tree.font())
                ff.setItalic(True)
                k.setFont(2, ff)
            else:
                k.setFirstColumnSpanned(True)
                found[("conn", bus)] = k
                found[("knot", bus)] = k

        def ref(parent, name, node, role, tip):
            """Another master of the connection `parent` drives: named, not repeated."""
            it = QTreeWidgetItem([name + "  ↗", "", tr("also drives this")])
            it.setIcon(0, blank())
            it.setData(0, NODE, node)
            it.setData(0, REF, role)
            it.setData(0, JOIN, True)
            ff = QFont(self.tree.font())
            ff.setItalic(True)
            it.setFont(0, ff)
            it.setFont(2, ff)
            it.setForeground(0, muted)
            it.setForeground(2, muted)
            it.setToolTip(0, tip)
            parent.addChild(it)
            rows.append(it)
            if node[0] == "master":
                found.setdefault(node, it)
            return it

        def others(parent, bridge, skip=None):
            """The masters of `bridge`'s interconnect after the one that drives it in this tree."""
            ms = A.xbar_masters(proj, bridge)
            drivers = A.drivers_of(proj, bridge)
            for i, m in enumerate(ms):
                if m.name == (skip.name if skip is not None else bridge.name):
                    continue
                inst = proj.get_instance(m.name) if i <= len(drivers) else None
                if inst is not None:
                    ref(parent, m.name, ("inst", m.name), "bridge",
                        tr("{0}: command sequencer, also a master of this interconnect (MASTER{1})").format(m.name, i)
                        + "\n" + tr("Click: select it"))
                else:
                    ref(parent, m.name, ("master", bridge.name, i), "master",
                        tr("{0}: extra master of this interconnect (MASTER{1})").format(m.name, i))

        def block(parent, inst, dim=False):
            it = QTreeWidgetItem([inst.name, "", hex32(inst.base)])
            it.setIcon(0, dot(role_of(inst)))
            it.setData(0, NODE, ("inst", inst.name))
            it.setFont(2, mono)
            it.setForeground(2, muted)
            parent.addChild(it)
            rows.append(it)
            if dim:
                it.setData(0, REF, "dim")
                it.setIcon(0, dot(role_of(inst), alpha=0.45))
                pale = QColor(theme.mix(t["muted"], t["surface"], 0.3))
                it.setForeground(0, pale)
                it.setForeground(2, pale)
                it.setToolTip(0, tr("{0}: a slave of the shared interconnect (shown in its own place too)").format(inst.name))
            return it

        def level(parent, bridge):
            """The slaves of `bridge`'s connection, under `parent` (the block that drives it)."""
            for inst in proj.level(bridge):
                it = block(parent, inst)
                found[("inst", inst.name)] = it
                if inst.bridge:
                    f = it.font(0)
                    f.setBold(True)
                    it.setFont(0, f)
                    target = A.driven(proj, inst)
                    if inst.sequencer and inst.drives:
                        tip = tr("Command sequencer · drives {0}").format(inst.drives) + "\n" + \
                            tr("A slave on the connection above, another master of {0}'s interconnect").format(inst.drives)
                    else:
                        tip = (tr("Command sequencer") if inst.sequencer else tr("Bridge")) + "\n" + \
                            tr("A slave on the connection above, the master of its own")
                    it.setToolTip(0, tip)
                    if target is not None and not inst.children:
                        others(it, target, inst)
                        knot(it, target, True)
                        for c in target.children:
                            block(it, c, True)
                    else:
                        others(it, inst)
                        if inst.children:
                            knot(it, inst)
                        level(it, inst)
                it.setExpanded(it.data(0, NODE) not in self.tree.collapsed)

        root = QTreeWidgetItem([proj.name or tr("Project"), "", ""])
        f = root.font(0)
        f.setBold(True)
        root.setFont(0, f)
        root.setIcon(0, QIcon(icons.pixmap("folder", 15, t["text"])))
        root.setData(0, NODE, ("proj",))
        root.setToolTip(0, tr("The project: where automatic addresses start"))
        self.tree.addTopLevelItem(root)
        root.setFirstColumnSpanned(True)
        rows.append(root)
        found[("proj",)] = root
        tops = A.xbar_masters(proj, None)
        top = QTreeWidgetItem([tops[0].name if tops else tr("Master"), "", ""])
        top.setIcon(0, dot("master"))
        top.setData(0, NODE, ("master", "", 0))
        f = top.font(0)
        f.setBold(True)
        top.setFont(0, f)
        top.setToolTip(0, tr("Master of the main bus"))
        root.addChild(top)
        rows.append(top)
        found[("master", "", 0)] = top
        for i in range(1, len(tops)):
            it = QTreeWidgetItem([tops[i].name, "", ""])
            it.setIcon(0, dot("master"))
            it.setData(0, NODE, ("master", "", i))
            it.setData(0, JOIN, True)
            it.setToolTip(0, tr("Master") + "\n" + tr("Shares the connection of {0}").format(top.text(0)))
            top.addChild(it)
            rows.append(it)
            found[("master", "", i)] = it
        if proj.level(None):
            knot(top, None)
        level(top, None)
        top.setExpanded(top.data(0, NODE) not in self.tree.collapsed)
        root.setExpanded(("proj",) not in self.tree.collapsed)
        for it in rows:
            it.setSizeHint(0, QSize(0, 30))
        self.tree.link_sel = self.node[1] if self.node[0] == "conn" else None
        cur = found.get(self.node)
        if cur is not None:
            self.tree.setCurrentItem(cur)
        else:
            self.tree.setCurrentItem(None)
            self.tree.clearSelection()
        self.tree.blockSignals(False)
        self._filter(self.search.text())
        self.tree.viewport().update()
        n = len(proj.all_instances()) + len(A.xbar_masters(proj, None))
        k = sum(1 for b in A.levels(proj) if proj.level(b))
        self.count_lbl.setText(tr("{0} blocks · {1} connections").format(n, k))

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

    def _show_conn(self):
        proj = self.proj
        b = self._bus()
        xbar = A.has_xbar(proj, b)
        nm, ns = len(A.xbar_masters(proj, b)), len(proj.level(b))
        self.bus_title.setText(self.conn_name(b))
        self.bus_chip.setText(tr("interconnect") if xbar else tr("direct link"))
        self.bus_chip.setProperty("state", "accent" if xbar else "ok")
        theme.repolish(self.bus_chip)
        driver = tr("from the top-level master") if b is None else tr("driven by bridge {0}").format(b.name)
        self.bus_sub.setText(tr("Connection · {0} masters, {1} slaves · {2}").format(nm, ns, driver))
        mode = A.connect_mode(proj, b)
        needs = A.needs_xbar(proj, b)
        self.mode_btns[mode].setChecked(True)
        self.mode_btns["direct"].setEnabled(not needs or mode == "direct")
        self.mode_btns["direct"].setToolTip("" if not needs else tr("A direct link needs one master and one slave"))
        self.xbar_form.setVisible(xbar)

    def _show_project(self):
        proj = self.proj
        self.pj_title.setText(proj.name or tr("Project"))
        self.pj_chip.setText(tr("project"))
        self.pj_chip.setProperty("state", "accent")
        theme.repolish(self.pj_chip)
        self.pj_sub.setText(tr("{0} blocks · {1} masters at the top level").format(
            len(proj.all_instances()), len(A.xbar_masters(proj, None))))
        rows = []
        for b in A.levels(proj):
            if proj.level(b):
                kind = tr("interconnect") if A.has_xbar(proj, b) else tr("direct link")
                rows.append(f"{self.conn_name(b)}  ·  {kind}")
        self.pj_conns.setText("\n".join(rows) or tr("No connections yet."))

    def _upper(self, inst):
        """How a block is reached: its port on the connection above."""
        proj = self.proj
        parent = proj.parent_of(inst)
        j = proj.level(parent).index(inst)
        if A.has_xbar(proj, parent):
            return tr("Slave port S{0} of the interconnect {1}").format(j, A.xbar_module(proj, parent))
        m = A.xbar_masters(proj, parent)
        return tr("Direct link from {0}").format(m[0].name if m else "—")

    def _show_bridge(self, inst):
        proj = self.proj
        self.br_title.setText(inst.name)
        self.br_chip.setText(tr("Command Sequencer") if inst.sequencer else tr("Bridge"))
        self.br_chip.setProperty("state", "ok")
        theme.repolish(self.br_chip)
        w = A.window_of(proj, inst)
        self.br_sub.setText(tr("Bridge · in the address map a subsystem of {0} with {1} entries").format(
            size_text(w), len(inst.children)))
        self.br_addr.setText(f"{hex32(inst.base)} – {hex32(inst.base + w - 1)}  ·  {size_text(w)}"
                             + (tr("\nown window {0}").format(size_text(inst.self_window)) if inst.self_window else ""))
        target = A.driven(proj, inst)
        own = self.conn_name(inst) if inst.children else self.conn_name(target) if target is not None else ""
        if target is not None and not inst.children:
            k = next((i for i, m in enumerate(A.xbar_masters(proj, target)) if m.name == inst.name), 0)
            side = tr("Master side: MASTER{0} of {1}, shared with {2}").format(k, own, target.name)
            self.br_sub.setText(tr("Command sequencer · drives the subsystem {0}").format(target.name))
        elif own:
            side = tr("Master side: drives {0}").format(own)
        else:
            side = tr("Master side: nothing behind it yet")
        self.br_conn.setText(tr("Slave side: {0}").format(self._upper(inst)) + "\n" + side)
        self.br_own.setText(tr("Show {0}").format(own) if own else "")
        self.br_own.setVisible(bool(own))
        self.br_hdl.setEnabled(inst.sequencer)
        self.br_drives_row.setVisible(inst.sequencer)
        if inst.sequencer:
            cb = self.br_drives
            cb.blockSignals(True)
            cb.clear()
            cb.addItem(tr("its own subsystem"), "")
            for b in A.drive_targets(proj, inst) if not inst.children else []:
                cb.addItem(b.name, b.name)
            if inst.drives and cb.findData(inst.drives) < 0:
                cb.addItem(inst.drives + "  ⚠", inst.drives)
            cb.setCurrentIndex(max(0, cb.findData(inst.drives)))
            cb.setEnabled(not inst.children)
            cb.blockSignals(False)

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
        self.sl_conn.setText(self._upper(inst))
        self.sl_regs.setEnabled(ip is not None)
        self.sl_hdl.setEnabled(not inst.external)

    def sync(self):
        """After either half redrew: the system tree, the inspector, the problems."""
        if not hasattr(self, "inspector"):
            return
        proj = self.proj
        if self.node[0] == "inst" and proj.get_instance(self.node[1]) is None:
            self.node = ("proj",)
        if self.node[0] in ("conn", "master") and self.node[1] and proj.get_instance(self.node[1]) is None:
            self.node = ("proj",)
        self._fill_tree()
        sel = self.node[1] if self.node[0] == "conn" else None
        if self.ic.system.link_sel != sel:
            self.ic.system.link_sel = sel
            self.ic.system.update()
        kind = self.node[0]
        inst = self._inst()
        if inst is not None and not inst.bridge:
            self._show_slave(inst)
            self.inspector.setCurrentIndex(1)
        elif inst is not None:
            self._show_bridge(inst)
            self.inspector.setCurrentIndex(3)
        elif kind == "proj":
            self._show_project()
            self.inspector.setCurrentIndex(2)
        else:
            self._show_conn()
            self.inspector.setCurrentIndex(0)
        errs = self.ic.all_errors() if proj.instances else [
            tr("Address map is empty: add a slave from the IP Library, an external slave or a subsystem.")]
        if not errs:
            n = len(A.xbar_levels(proj))
            direct = sum(1 for b in A.levels(proj) if proj.level(b)) - n
            self.issues.ok_text = (self.am.issues.ok_text + " · " + tr("{0} interconnects").format(n)
                                   + (" · " + tr("{0} direct links").format(direct) if direct else ""))
        self.issues.set_issues(errs)
        self.gen_btn.setEnabled(not errs)

    def on_project_modified(self):
        self.sync()

    def on_project_replaced(self):
        self.node = ("proj",)
        self.sync()

    def on_theme(self):
        self.issues.retint()
        self.legend.update()
        self.sync()
