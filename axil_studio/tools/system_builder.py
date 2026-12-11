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
from PySide6.QtWidgets import (QButtonGroup, QComboBox, QFormLayout, QGridLayout, QInputDialog, QMessageBox, QFrame, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMenu,
                               QPushButton, QScrollArea, QSpinBox, QSplitter, QStackedWidget, QStyle, QStyledItemDelegate, QTabBar, QTreeWidget,
                               QToolTip, QTreeWidgetItem, QVBoxLayout, QWidget)

from axil_studio import icons, theme, ui
from axil_studio.core import addrmap as A
from axil_studio.core import regmap_xlsx
from axil_studio.core.model import hex32
from axil_studio.core import cmdseq
from axil_studio.core import generators as GN
from axil_studio.core.model import parse_int
from axil_studio.dialogs import mono_edit, size_text, window_choices
from axil_studio.i18n import language, tr
from axil_studio.tools.address_map import BRIDGE, AddressMapPage
from axil_studio.tools import gen_config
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


class GenSettingsCard(QFrame):
    """IP settings of an instance whose IP has an HDL generator: a card with the generator, a state
    badge, the values the generator reported as tiles (two columns) and the Configure… button."""

    def __init__(self, on_configure):
        super().__init__()
        self.setObjectName("GenCard")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 12, 12, 12)
        lay.setSpacing(10)
        head = QHBoxLayout()
        head.setSpacing(10)
        self.tile_icon = QLabel()
        self.tile_icon.setObjectName("GenIcon")
        self.tile_icon.setFixedSize(30, 30)
        self.tile_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        head.addWidget(self.tile_icon, 0, Qt.AlignmentFlag.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(1)
        self.title = QLabel()
        self.title.setObjectName("GenTitle")
        self.title.setWordWrap(True)
        self.sub = ui.label("", "muted", wrap=True)
        col.addWidget(self.title)
        col.addWidget(self.sub)
        head.addLayout(col, 1)
        self.state = ui.Pill()
        head.addWidget(self.state, 0, Qt.AlignmentFlag.AlignTop)
        lay.addLayout(head)
        self.tiles_w = QWidget()
        self.tiles = QGridLayout(self.tiles_w)
        self.tiles.setContentsMargins(0, 0, 0, 0)
        self.tiles.setHorizontalSpacing(6)
        self.tiles.setVerticalSpacing(6)
        self.tiles.setColumnStretch(0, 1)
        self.tiles.setColumnStretch(1, 1)
        lay.addWidget(self.tiles_w)
        self._tiles = []
        # values the generator computed from the settings (divider, real baud, register count …)
        self.res_w = QFrame()
        self.res_w.setObjectName("GenResults")
        rl = QVBoxLayout(self.res_w)
        rl.setContentsMargins(10, 8, 10, 8)
        rl.setSpacing(4)
        cap = QLabel(tr("RESULT"))
        cap.setObjectName("GenResCap")
        rl.addWidget(cap)
        self.res = QGridLayout()
        self.res.setHorizontalSpacing(12)
        self.res.setVerticalSpacing(3)
        self.res.setColumnStretch(0, 3)
        self.res.setColumnStretch(1, 2)
        rl.addLayout(self.res)
        self._res = []
        lay.addWidget(self.res_w)
        self.note = ui.label("", "muted", wrap=True)
        lay.addWidget(self.note)
        self.btn = ui.button(tr("Configure…"), "generator", "primary", on_configure,
                             tr("Open the IP's generator: its settings (clock, channels …) and the register map they give"))
        lay.addWidget(self.btn)
        theme.manager().changed.connect(self.restyle)
        self.restyle()

    def restyle(self):
        t = theme.manager().tokens
        self.setStyleSheet(
            f"#GenCard {{ background: {t['surface2']}; border: 1px solid {t['border']}; border-radius: 10px; }}"
            f"#GenIcon {{ background: {t['accent_soft']}; border-radius: 8px; }}"
            f"#GenTitle {{ font-weight: 600; color: {t['text']}; }}"
            f"#GenTile {{ background: {t['surface']}; border: 1px solid {t['border']}; border-radius: 8px; }}"
            f"#GenTileCap {{ color: {t['muted']}; font-size: 11px; }}"
            f"#GenTileVal {{ color: {t['text']}; font-weight: 600; }}"
            f"#GenResults {{ background: {t['surface']}; border: 1px dashed {t['border']}; border-radius: 8px; }}"
            f"#GenResCap {{ color: {t['faint']}; font-size: 10px; font-weight: 600; letter-spacing: 0.5px; }}"
            f"#GenResKey {{ color: {t['muted']}; }}"
            f"#GenResVal {{ color: {t['text']}; font-weight: 600; }}")
        self.tile_icon.setPixmap(icons.pixmap("generator", 16, t["accent"]))

    def set(self, title, sub, state, state_kind, rows, note, enabled=True, results=()):
        self.title.setText(title)
        self.sub.setText(sub)
        self.sub.setVisible(bool(sub))
        self.state.set(state, state_kind)
        self.state.setVisible(bool(state))
        while len(self._tiles) < len(rows):
            k = len(self._tiles)
            box = QFrame()
            box.setObjectName("GenTile")
            bl = QVBoxLayout(box)
            bl.setContentsMargins(9, 6, 9, 7)
            bl.setSpacing(1)
            cap, val = QLabel(), QLabel()
            cap.setObjectName("GenTileCap")
            val.setObjectName("GenTileVal")
            cap.setWordWrap(True)
            val.setWordWrap(True)
            val.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            bl.addWidget(cap)
            bl.addWidget(val)
            self.tiles.addWidget(box, k // 2, k % 2)
            self._tiles.append((box, cap, val))
        for k, (box, cap, val) in enumerate(self._tiles):
            box.setVisible(k < len(rows))
            if k < len(rows):
                cap.setText(str(rows[k][0]))
                val.setText(str(rows[k][1]))
        self.tiles_w.setVisible(bool(rows))
        while len(self._res) < len(results):
            k = len(self._res)
            key, val = QLabel(), QLabel()
            key.setObjectName("GenResKey")
            val.setObjectName("GenResVal")
            key.setWordWrap(True)
            val.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop)
            val.setWordWrap(True)
            val.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            self.res.addWidget(key, k, 0, Qt.AlignmentFlag.AlignTop)
            self.res.addWidget(val, k, 1)
            self._res.append((key, val))
        for k, (key, val) in enumerate(self._res):
            on = k < len(results)
            key.setVisible(on)
            val.setVisible(on)
            if on:
                key.setText(str(results[k][0]))
                val.setText(str(results[k][1]))
        self.res_w.setVisible(bool(results))
        self.note.setText(note)
        self.note.setVisible(bool(note))
        self.btn.setEnabled(enabled)


class PropGrid(QWidget):
    """A property sheet: muted names on the left, values (monospace, selectable) on the right,
    an optional muted note after a value. set_rows() replaces the rows."""

    def __init__(self):
        super().__init__()
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 2, 0, 2)
        self.grid.setHorizontalSpacing(14)
        self.grid.setVerticalSpacing(5)
        self.grid.setColumnStretch(1, 1)
        self._cells = []

    def set_rows(self, rows):
        while len(self._cells) < len(rows):
            k = len(self._cells)
            name = ui.label("", "muted")
            value = ui.label("", "mono", wrap=True)
            value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            note = ui.label("", "muted")
            note.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.grid.addWidget(name, k, 0, Qt.AlignmentFlag.AlignTop)
            self.grid.addWidget(value, k, 1)
            self.grid.addWidget(note, k, 2, Qt.AlignmentFlag.AlignTop)
            self._cells.append((name, value, note))
        for k, cells in enumerate(self._cells):
            on = k < len(rows)
            for c in cells:
                c.setVisible(on)
            if on:
                key, val, note = (tuple(rows[k]) + ("",))[:3]
                cells[0].setText(key)
                cells[1].setText(val)
                cells[2].setText(note)


class RoleLegend(QWidget):
    """One swatch per block role, in the diagram's colours."""

    ROLES = (("master", tr("Master")), ("ip", tr("Slave")), ("xbar", tr("Interconnect")),
             ("bridge", tr("Bridge (sequencer)")))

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
    subtitle = tr("The whole system in one place: masters, slaves and bridges, their addresses and the connections between them.")
    description = tr("Address map and connections together: IP instances, external slaves and bridges (subsystems in the address map) with automatic or fixed base addresses and windows; every connection from its masters to its slaves (an interconnect where one is needed, otherwise a direct link); overlap checks; whole-system and pin diagrams (PDF, draw.io); Excel, C header and assembler include exports. The HDL Generator writes the interconnects.")
    icon_name = "system"
    hub_text = tr("Addresses, blocks and connections")

    def __init__(self, ctx, parent=None):
        super().__init__(ctx, parent)
        self._syncing = False
        self._filling = False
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
        bus, bl = self._page()
        self.bus_title, self.bus_chip, self.bus_sub = self._head(bl)
        self.bus_props = PropGrid()
        bl.addWidget(self.bus_props)
        bl.addWidget(ui.Divider())
        bl.addWidget(ui.section(tr("TYPE"), tr("Auto: an interconnect (crossbar) when the connection has more than one master or slave; with one of each the master is wired straight to the slave (at the top level only when that slave decodes the whole address itself, as a command sequencer does, so a wrong address still gets a decode error). Crossbar: always an interconnect (room for more ports). Direct: no interconnect; only with one master and one slave.")))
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
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(6)
        form.addRow(ui.label(tr("Module"), "muted"), ic.module_ed)
        bl.addWidget(self.xbar_form)
        bl.addWidget(ui.Divider())
        mh = QHBoxLayout()
        mh.setSpacing(2)
        mh.addWidget(ui.label(tr("MASTERS"), "section"))
        mh.addStretch(1)
        self.m_up, self.m_down = self._updown(lambda: ic.move_master(-1), lambda: ic.move_master(1),
                                              tr("Move the selected master one port up"),
                                              tr("Move the selected master one port down"))
        mh.addWidget(self.m_up)
        mh.addWidget(self.m_down)
        mh.addWidget(ui.button(tr("Add master"), "plus", "ghost", ic.add_master, tr("New master on this connection")))
        bl.addLayout(mh)
        bl.addWidget(ic.master_tbl)
        # the selected master's settings when a generator makes it (e.g. the hexbus Debug Bridge)
        self.m_gen_box = QWidget()
        mgl = QVBoxLayout(self.m_gen_box)
        mgl.setContentsMargins(0, 4, 0, 0)
        mgl.setSpacing(8)
        mgl.addWidget(ui.label(tr("MASTER SETTINGS"), "section"))
        self.m_gen_card = GenSettingsCard(self.configure_master)
        mgl.addWidget(self.m_gen_card)
        self.m_gen_box.hide()
        bl.addWidget(self.m_gen_box)
        bl.addWidget(ui.Divider())
        sh = QHBoxLayout()
        sh.setSpacing(2)
        sh.addWidget(ui.label(tr("SLAVES"), "section"))
        sh.addStretch(1)
        self.s_up, self.s_down = self._updown(lambda: self.move_slave(-1), lambda: self.move_slave(1),
                                              tr("Move the selected slave one port up"),
                                              tr("Move the selected slave one port down"))
        sh.addWidget(self.s_up)
        sh.addWidget(self.s_down)
        self.add_slave_btn = ui.button(tr("Add slave"), "plus", "ghost", None,
                                       tr("Add a slave or a bridge to this connection"))
        self.slave_menu = QMenu(self.add_slave_btn)
        self.slave_menu.aboutToShow.connect(lambda: self._fill_add_menu(self.slave_menu, False))
        self.add_slave_btn.setMenu(self.slave_menu)
        sh.addWidget(self.add_slave_btn)
        bl.addLayout(sh)
        bl.addWidget(ic.slave_note)
        bl.addWidget(ic.slave_tbl)
        bl.addStretch(1)
        self.inspector.addWidget(self._scroll(bus))

        # ---- a slave: an IP instance or an external slave; every setting is edited right here
        sl, ll = self._page()
        self.sl_regs = self._tool("regmap", am.edit_regs, tr("Open the register map in the Register Map Editor"))
        self.sl_hdl = self._tool("generator", self._open_hdl, tr("The block of this instance in the HDL Generator"))
        self.sl_title, self.sl_chip, self.sl_sub = self._head(
            ll, [self.sl_regs, self.sl_hdl, self._tool("trash", lambda: am.delete_slave(self._inst()),
                                                      tr("Remove from the address map"), "danger")])
        ll.addWidget(ui.label(tr("SETTINGS"), "section"))
        g = self._grid(ll)
        self.sl_name = self._name_edit(g, 0)
        self.sl_base, self.sl_lock = self._base_edit(g, 1)
        self.sl_size = self._holder(g, 2, tr("Size"))
        self.sl_span = mono_edit()
        self.sl_span.setToolTip(tr("Bytes the external slave uses (its window is at least this large)"))
        self.sl_span.editingFinished.connect(self._span_edited)
        self.sl_span_lbl = ui.label(tr("Used"), "muted")
        g.addWidget(self.sl_span_lbl, 3, 0)
        g.addWidget(self.sl_span, 3, 1, 1, 2)
        # IP settings (the IP's HDL generator): they can change the register map, so they are set here
        self.gen_box = QWidget()
        gl = QVBoxLayout(self.gen_box)
        gl.setContentsMargins(0, 0, 0, 0)
        gl.setSpacing(8)
        gl.addWidget(ui.Divider())
        gl.addWidget(ui.label(tr("IP SETTINGS"), "section"))
        self.gen_card = GenSettingsCard(self.configure_ip)
        self.gen_btn = self.gen_card.btn
        gl.addWidget(self.gen_card)
        ll.addWidget(self.gen_box)
        self._gen_cache = None
        self._gen_procs = []
        ll.addWidget(ui.Divider())
        ll.addWidget(ui.label(tr("ADDRESS"), "section"))
        self.sl_addr = PropGrid()
        ll.addWidget(self.sl_addr)
        ll.addWidget(ui.Divider())
        ll.addWidget(ui.label(tr("PORT"), "section"))
        self.sl_port = PropGrid()
        ll.addWidget(self.sl_port)
        ll.addStretch(1)
        self.inspector.addWidget(self._scroll(sl))

        # ---- the project: where automatic addresses start
        pj, pl = self._page()
        self.pj_title, self.pj_chip, self.pj_sub = self._head(pl)
        pl.addWidget(ui.label(tr("SUMMARY"), "section"))
        self.pj_sum = PropGrid()
        pl.addWidget(self.pj_sum)
        pl.addWidget(ui.Divider())
        pl.addWidget(ui.section(tr("ADDRESSING"), tr("Automatic slaves are placed from the start address, in list order, aligned to their windows; an IP without a size of its own gets the default window.")))
        tf = QFormLayout()
        tf.setContentsMargins(0, 0, 0, 0)
        tf.setHorizontalSpacing(14)
        tf.setVerticalSpacing(6)
        tf.addRow(ui.label(tr("Start address"), "muted"), am.start_ed)
        tf.addRow(ui.label(tr("Default window"), "muted"), am.window_cb)
        pl.addLayout(tf)
        pl.addWidget(ui.Divider())
        pl.addWidget(ui.label(tr("CONNECTIONS"), "section"))
        self.pj_conns = PropGrid()
        pl.addWidget(self.pj_conns)
        pl.addStretch(1)
        self.inspector.addWidget(self._scroll(pj))

        # ---- a bridge (in the address map: a subsystem); every setting is edited right here
        br, rl = self._page()
        self.br_own = self._tool("interconnect", self._select_own_conn,
                                 tr("The connection this bridge drives: type, masters and slaves"))
        self.br_hdl = self._tool("generator", self._open_hdl, tr("The block of this bridge in the HDL Generator"))
        self.br_title, self.br_chip, self.br_sub = self._head(
            rl, [self.br_own, self.br_hdl, self._tool("trash", lambda: am.delete_slave(self._inst()),
                                                     tr("Remove the subsystem with its contents"), "danger")])
        rl.addWidget(ui.label(tr("SETTINGS"), "section"))
        g = self._grid(rl)
        self.br_name = self._name_edit(g, 0)
        self.br_kind = QComboBox()
        self.br_kind.addItem(tr("Group of slaves"), "")
        self.br_kind.addItem(tr("Command sequencer (cmd_seq)"), cmdseq.TYPE)
        self.br_kind.setToolTip(tr("Group of slaves: the subsystem only groups the slaves behind it. Command sequencer: a cmd_seq block runs programs on the slaves behind it; its registers are the first 64 KB of the window and everything else is forwarded unchanged."))
        self.br_kind.currentIndexChanged.connect(self._kind_edited)
        g.addWidget(ui.label(tr("Type"), "muted"), 1, 0)
        g.addWidget(self.br_kind, 1, 1, 1, 2)
        self.br_base, self.br_lock = self._base_edit(g, 2)
        self.br_size = self._holder(g, 3, tr("Size"))
        self.br_ownw = QComboBox()
        self.br_ownw.addItem(tr("none"), 0)
        for w in window_choices(0x100):
            self.br_ownw.addItem(size_text(w), w)
        self.br_ownw.currentIndexChanged.connect(self._own_edited)
        g.addWidget(ui.label(tr("Own window"), "muted"), 4, 0)
        g.addWidget(self.br_ownw, 4, 1, 1, 2)
        self.br_seq = QWidget()
        sq = QVBoxLayout(self.br_seq)
        sq.setContentsMargins(0, 0, 0, 0)
        sq.setSpacing(8)
        sq.addWidget(ui.Divider())
        sq.addWidget(ui.label(tr("SEQUENCER"), "section"))
        sg = QGridLayout()
        sg.setContentsMargins(0, 0, 0, 0)
        sg.setHorizontalSpacing(14)
        sg.setVerticalSpacing(6)
        sg.setColumnStretch(1, 1)
        texts = {"IMEM_AW": (tr("I-mem bits"), tr("I-mem address bits")),
                 "DMEM_AW": (tr("D-mem bits"), tr("D-mem address bits")),
                 "PT_TIMEOUT": (tr("Pass-through"), tr("Pass-through timeout (cycles)")),
                 "BUS_TIMEOUT": (tr("Bus timeout"), tr("Sequencer bus timeout (cycles, 0 = none)"))}
        self.br_spin = {}
        for k, (key, (lo, hi)) in enumerate(cmdseq.LIMITS.items()):
            sp = QSpinBox()
            sp.setRange(lo, hi)
            sp.setKeyboardTracking(False)
            sp.valueChanged.connect(self._seq_edited)
            sp.setToolTip(texts[key][1])
            self.br_spin[key] = sp
            lbl = ui.label(texts[key][0], "muted")
            lbl.setToolTip(texts[key][1])
            sg.addWidget(lbl, k, 0)
            sg.addWidget(sp, k, 1)
        sq.addLayout(sg)
        sg.setColumnStretch(1, 1)
        self.br_seq_info = ui.label("", "muted", wrap=True)
        sq.addWidget(self.br_seq_info)
        rl.addWidget(self.br_seq)
        rl.addWidget(ui.Divider())
        rl.addWidget(ui.label(tr("ADDRESS"), "section"))
        self.br_addr = PropGrid()
        rl.addWidget(self.br_addr)
        rl.addWidget(ui.Divider())
        rl.addWidget(ui.label(tr("PORTS"), "section"))
        self.br_ports = PropGrid()
        rl.addWidget(self.br_ports)
        rl.addStretch(1)
        self.inspector.addWidget(self._scroll(br))

        right = ui.Card(margins=0, spacing=0)
        right.lay.addWidget(self.inspector)
        right.setMinimumWidth(380)
        return right

    @staticmethod
    def _page():
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(8)
        return w, lay

    @staticmethod
    def _head(lay, tools=()):
        """Kind (small caps) over the name, a chip and small tool buttons on the right."""
        sub = ui.label("", "section")
        lay.addWidget(sub)
        row = QHBoxLayout()
        row.setSpacing(4)
        title = ui.label("", "cardTitle")
        title.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        chip = ui.label("", "pill")
        row.addWidget(title)
        row.addSpacing(4)
        row.addWidget(chip)
        row.addStretch(1)
        for t in tools:
            row.addWidget(t)
        lay.addLayout(row)
        lay.addSpacing(4)
        return title, chip, sub

    @staticmethod
    def _tool(icon, slot, tip, token=None):
        b = ui.button("", icon, "ghost", slot, tip, icon_token=token)
        b.setFixedSize(30, 28)
        return b

    @staticmethod
    def _updown(up, down, tip_up, tip_down):
        u = ui.button("↑", None, "ghost", up, tip_up)
        d = ui.button("↓", None, "ghost", down, tip_down)
        for b in (u, d):
            b.setFixedWidth(30)
        return u, d

    @staticmethod
    def _grid(lay):
        g = QGridLayout()
        g.setContentsMargins(0, 0, 0, 0)
        g.setHorizontalSpacing(14)
        g.setVerticalSpacing(6)
        g.setColumnStretch(1, 1)
        lay.addLayout(g)
        return g

    def _name_edit(self, g, row):
        ed = QLineEdit()
        ed.setToolTip(tr("Name of the instance: a letter, then letters, digits and _"))
        ed.editingFinished.connect(lambda ed=ed: self._name_edited(ed))
        g.addWidget(ui.label(tr("Name"), "muted"), row, 0)
        g.addWidget(ed, row, 1, 1, 2)
        return ed

    def _base_edit(self, g, row):
        ed = mono_edit()
        ed.setToolTip(tr("Base address; a typed address is kept (locked)"))
        ed.editingFinished.connect(lambda ed=ed: self._base_edited(ed))
        lock = ui.button("", "unlock", "ghost", lambda: self._inst() and self.am._toggle_lock(self._inst()))
        lock.setFixedWidth(30)
        g.addWidget(ui.label(tr("Base"), "muted"), row, 0)
        g.addWidget(ed, row, 1)
        g.addWidget(lock, row, 2)
        return ed, lock

    @staticmethod
    def _holder(g, row, text):
        box = QWidget()
        lay = QHBoxLayout(box)
        lay.setContentsMargins(0, 0, 0, 0)
        g.addWidget(ui.label(text, "muted"), row, 0)
        g.addWidget(box, row, 1, 1, 2)
        return lay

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
                           (tr("Add bridge (subsystem)…"), am.add_bridge), (tr("Add command sequencer…"), am.add_sequencer), (tr("Add master"), ic.add_master),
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
        m.addAction(tr("Command sequencer…") + where, am.add_sequencer)
        if with_master:
            m.addSeparator()
            m.addAction(tr("Master") + where, self.ic.add_master)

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

    # ---------------------------------------------------------------- IP settings (HDL generator)
    def _gens(self, fresh=False):
        libs = tuple(getattr(lib, "path", "") for lib in getattr(self.ctx, "libraries", []))
        cache = getattr(self, "_gen_cache", None)
        if fresh or cache is None or cache[0] != libs:
            self._gen_cache = (libs, gen_config.discover(self.ctx)[0])
        return self._gen_cache[1]

    def _show_ip_settings(self, inst, ip):
        gid = getattr(ip, "hdl_gen", "") if ip is not None else ""
        self.gen_box.setVisible(bool(gid))
        if not gid:
            return
        gen = self._gens().get(gid)
        if gen is None:
            self.gen_card.set(gid, "", tr("not found"), "err", [],
                              tr("Generator '{0}' not found: add the folder of its IP package or open its library.").format(gid),
                              enabled=False)
            return
        e = ((self.proj.hdl_gen or {}).get("blocks", {})).get(inst.name, {})
        rows, results = self._gen_rows(e)
        if gen.wrap:
            note = tr("Settings of this instance (its HDL block).")
        else:
            note = tr("Settings of this instance: its register map, its slave and its HDL follow them.")
        sub = gen.label(language()) + (f" · {gen.version}" if gen.version else "")
        if e:
            self.gen_card.set(tr("This instance"), sub, tr("configured"), "ok", rows, note, results=results)
        else:
            self.gen_card.set(tr("This instance"), sub, tr("defaults"), "", rows,
                              note + " " + tr("Not configured yet: the generator's defaults are used."),
                              results=results)

    @staticmethod
    def _gen_rows(e):
        """(setting tiles, computed results) of a stored generator result. Results stored before the
        generators reported their settings: the raw settings."""
        info = [tuple(r) for r in e.get("info") or [] if r and r[0]]
        shown = [tuple(r) for r in e.get("shown") or [] if r and r[0]]
        if not shown:
            shown = [(k, str(v)) for k, v in sorted((e.get("settings") or {}).items())]
        if not shown and not info and e.get("summary"):
            shown = [(tr("Summary"), e["summary"])]
        return shown, info

    def configure_ip(self):
        inst = self._inst()
        return self.configure_block(inst.name) if inst is not None else None

    def configure_master(self):
        name = self._sel_master()
        return self.configure_block(name) if name else None

    def configure_block(self, name):
        """Open the generator window of an instance or a master; its result is kept in the project."""

        def done(name, gid, res, free):
            try:
                GN.store(self.proj, name, gid, res, free)
            except GN.GeneratorError as exc:
                QMessageBox.warning(self, self.title, str(exc))
                return
            self.ctx.mark_modified(self.am.tool_id)
            self.status(tr("{0}: {1}").format(name, res.get("summary", "")))

        def failed(text):
            QMessageBox.warning(self, self.title, text)

        self._gen_procs = [p for p in self._gen_procs if p.state() != p.ProcessState.NotRunning]
        p = gen_config.start(self, self.proj, self._gens(True), name, done, failed)
        if p is not None:
            self._gen_procs.append(p)
            self.status(tr("{0}: generator window open").format(name))
        return p

    def _sel_master(self):
        """The name of the selected master (a master node of the tree), else ""."""
        if self.node[0] != "master":
            return ""
        b = self.proj.get_instance(self.node[1]) if self.node[1] else None
        ms = A.xbar_masters(self.proj, b)
        i = self.node[2]
        return ms[i].name if 0 <= i < len(ms) else ""

    def _show_master_settings(self):
        name = self._sel_master()
        gid = next((g for n, g, _w in GN.masters(self.proj) if n == name), "") if name else ""
        self.m_gen_box.setVisible(bool(gid))
        if not gid:
            return
        gen = self._gens().get(gid)
        if gen is None:
            self.m_gen_card.set(name, gid, tr("not found"), "err", [],
                                tr("Generator '{0}' not found: add the folder of its IP package or open its library.").format(gid),
                                enabled=False)
            return
        e = ((self.proj.hdl_gen or {}).get("blocks", {})).get(name, {})
        rows, results = self._gen_rows(e)
        sub = gen.label(language()) + (f" · {gen.version}" if gen.version else "")
        note = tr("Settings of this master (its HDL block).")
        if e:
            self.m_gen_card.set(name, sub, tr("configured"), "ok", rows, note, results=results)
        else:
            self.m_gen_card.set(name, sub, tr("defaults"), "", rows,
                                note + " " + tr("Not configured yet: the generator's defaults are used."), results=results)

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
            self.select_node(("conn", inst.name))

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
        drives this"). One command sequencer per subsystem: the subsystem's bridge itself."""
        proj = self.proj
        t = theme.manager().tokens
        mono = theme.mono_font()
        muted = QColor(t["muted"])
        self.tree.blockSignals(True)
        self.tree.clear()
        found = {}
        rows = []

        def knot(it, bridge):
            """The connection of `bridge` (None = the main bus), driven by `it`: a row of its own
            under it, after the other masters and before the slaves."""
            bus = bridge.name if bridge else ""
            xbar = A.has_xbar(proj, bridge)
            it.setData(0, CONN, (bus, xbar))
            ns = len(proj.level(bridge))
            nm = len(A.xbar_masters(proj, bridge))
            label = f"{A.xbar_module(proj, bridge)} · {nm}×{ns}" if xbar else tr("direct link")
            k = QTreeWidgetItem([" " + label, "", ""])
            k.setData(0, NODE, ("conn", bus))
            k.setData(0, KNOT, (bus, xbar))
            k.setForeground(0, QColor(theme.block_colors("xbar", t)[2] if xbar else t["ok_t"]))
            kf = QFont(mono)
            kf.setBold(True)
            kf.setPixelSize(11)
            k.setFont(0, kf)
            k.setToolTip(0, (tr("Interconnect") if xbar else tr("Direct link")) + "\n"
                         + tr("Click: change the connection type"))
            it.addChild(k)
            rows.append(k)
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

        def others(parent, bridge):
            """The masters of `bridge`'s interconnect after the one that drives it in this tree."""
            for i, m in enumerate(A.xbar_masters(proj, bridge)):
                if i > 0:
                    ref(parent, m.name, ("master", bridge.name, i), "master",
                        tr("{0}: extra master of this interconnect (MASTER{1})").format(m.name, i))

        def block(parent, inst):
            it = QTreeWidgetItem([inst.name, "", hex32(inst.base)])
            it.setIcon(0, dot(role_of(inst)))
            it.setData(0, NODE, ("inst", inst.name))
            it.setFont(2, mono)
            it.setForeground(2, muted)
            parent.addChild(it)
            rows.append(it)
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
                    it.setToolTip(0, (tr("Command sequencer") if inst.sequencer else tr("Bridge")) + "\n" +
                                  tr("A slave on the connection above, the master of its own"))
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
        self.bus_chip.setText(f"{nm}×{ns}" if xbar else tr("direct"))
        self.bus_chip.setProperty("state", "accent" if xbar else "ok")
        theme.repolish(self.bus_chip)
        self.bus_sub.setText(tr("INTERCONNECT") if xbar else tr("DIRECT LINK"))
        rows = [(tr("Upstream"), tr("main bus") if b is None else tr("bridge {0}").format(b.name)),
                (tr("Masters"), str(nm)), (tr("Slaves"), str(ns))]
        if b is not None:
            w = A.window_of(proj, b)
            rows.append((tr("Window"), f"{hex32(b.base + b.self_window)} – {hex32(b.base + w - 1)}"))
        self.bus_props.set_rows(rows)
        mode = A.connect_mode(proj, b)
        needs = A.needs_xbar(proj, b)
        self.mode_btns[mode].setChecked(True)
        self.mode_btns["direct"].setEnabled(not needs or mode == "direct")
        self.mode_btns["direct"].setToolTip("" if not needs else tr("A direct link needs one master and one slave"))
        self.xbar_form.setVisible(xbar)
        self._show_master_settings()
        for tbl in (self.ic.master_tbl, self.ic.slave_tbl):       # as tall as its rows, no empty well
            h = tbl.horizontalHeader().height() + sum(tbl.rowHeight(r) for r in range(tbl.rowCount()))
            tbl.setFixedHeight(h + 2 * tbl.frameWidth() + (tbl.horizontalScrollBar().sizeHint().height()
                                                            if tbl.horizontalScrollBar().isVisible() else 0) + 2)

    def _show_project(self):
        proj = self.proj
        self.pj_title.setText(proj.name or tr("Project"))
        self.pj_chip.setText(tr("project"))
        self.pj_chip.setProperty("state", "accent")
        theme.repolish(self.pj_chip)
        self.pj_sub.setText(tr("SYSTEM"))
        lv = [b for b in A.levels(proj) if proj.level(b)]
        nx = sum(1 for b in lv if A.has_xbar(proj, b))
        sl = A.xbar_slaves(proj) if proj.instances else []
        rows = [(tr("Blocks"), str(len(proj.all_instances()))),
                (tr("Top masters"), ", ".join(m.name for m in A.xbar_masters(proj, None))),
                (tr("Interconnects"), str(nx)), (tr("Direct links"), str(len(lv) - nx))]
        if sl:
            rows.append((tr("Address range"), f"{hex32(min(x.base for x in sl))} – "
                                              f"{hex32(max(x.base + x.window for x in sl) - 1)}"))
        self.pj_sum.set_rows(rows)
        conns = [(self.conn_name(b), "", f"{len(A.xbar_masters(proj, b))}×{len(proj.level(b))}"
                  if A.has_xbar(proj, b) else tr("direct")) for b in lv]
        self.pj_conns.set_rows(conns or [(tr("No connections yet."), "")])

    def _upper(self, inst):
        """How a block is reached: its port on the connection above."""
        proj = self.proj
        parent = proj.parent_of(inst)
        j = proj.level(parent).index(inst)
        if A.has_xbar(proj, parent):
            return f"S{j} · {A.xbar_module(proj, parent)}"
        m = A.xbar_masters(proj, parent)
        return tr("direct from {0}").format(m[0].name if m else "—")

    # ---- inline edits of the selected slave or bridge
    def _name_edited(self, ed):
        inst = self._inst()
        name = ed.text().strip()
        if self._filling or inst is None or not ed.isModified() or name == inst.name:
            return
        ed.setModified(False)
        if not name or not self.am._name_ok(inst, name):
            return self.sync()
        old = self.node
        self.node = ("inst", name)
        if self.am._guarded(lambda: self.am._rename(inst, name), name) is False:
            self.node = old
            self.sync()

    def _base_edited(self, ed):
        inst = self._inst()
        if self._filling or inst is None or not ed.isModified():
            return
        ed.setModified(False)
        text = ed.text().strip()
        try:
            v = parse_int(text)
        except ValueError:
            self.status(tr("The address must be a number (e.g. 0x80000000)"))
            return self.sync()
        if v == inst.base and inst.fixed:
            return
        w = A.window_of(self.proj, inst)
        if not 0 <= v <= 0xFFFFFFFF:
            QMessageBox.warning(self, self.title, tr("Base address must fit in 32 bits"))
            return self.sync()
        if v & (w - 1):
            QMessageBox.warning(self, self.title, tr("{0} is not aligned to the {2} window of {1}.").format(hex32(v), inst.name, size_text(w)))
            return self.sync()
        if self.am._guarded(lambda: A.set_base(self.proj, inst, v), inst) is False:
            self.sync()

    def _span_edited(self):
        inst = self._inst()
        if self._filling or inst is None or not inst.external or not self.sl_span.isModified():
            return
        self.sl_span.setModified(False)
        try:
            v = parse_int(self.sl_span.text().strip())
        except ValueError:
            return self.sync()
        if v == inst.span:
            return
        if v <= 0:
            return self.sync()
        if self.am._guarded(lambda: setattr(inst, "span", v), inst) is False:
            self.sync()

    def _kind_edited(self, *_):
        inst = self._inst()
        kind = self.br_kind.currentData() or ""
        if self._filling or inst is None or kind == inst.kind:
            return

        def apply():
            inst.kind = kind
            if kind:
                inst.self_window = cmdseq.OWN_WINDOW
                inst.seq = dict(cmdseq.DEFAULTS, **(inst.seq or {}))
            else:
                inst.seq = None
        if self.am._guarded(apply, inst) is False:
            self.sync()

    def _own_edited(self, *_):
        inst = self._inst()
        w = self.br_ownw.currentData() or 0
        if self._filling or inst is None or w == inst.self_window:
            return
        if self.am._guarded(lambda: setattr(inst, "self_window", w), inst) is False:
            self.sync()

    def _seq_edited(self, *_):
        inst = self._inst()
        if self._filling or inst is None or not inst.sequencer:
            return
        seq = {k: sp.value() for k, sp in self.br_spin.items()}
        if seq == dict(cmdseq.DEFAULTS, **(inst.seq or {})):
            return
        self.am._guarded(lambda: setattr(inst, "seq", seq), inst)

    def move_slave(self, delta):
        """Move the selected slave of the connection one port up or down (its place in the bus)."""
        rows = self.ic.slave_tbl.selectionModel().selectedRows()
        if not rows:
            return
        j = rows[0].row()
        level = self.proj.level(self._bus())
        if not (0 <= j < len(level) and 0 <= j + delta < len(level)):
            return
        if self.am._guarded(lambda: level.insert(j + delta, level.pop(j))) is not False:
            self.ic.slave_tbl.selectRow(j + delta)

    def _fill_common(self, inst, name_ed, base_ed, lock, size_lay):
        name_ed.setText(inst.name)
        base_ed.setText(hex32(inst.base))
        lock.setIcon(icons.icon("lock" if inst.fixed else "unlock", "accent" if inst.fixed else "text", 16))
        lock.setToolTip(tr("Fixed address: click to make it automatic") if inst.fixed
                        else tr("Automatic address: click to lock it"))
        while size_lay.count():
            w = size_lay.takeAt(0).widget()
            if w is not None:
                w.deleteLater()
        cb = self.am._size_combo(inst, A.xbar_slaves(self.proj, self.proj.parent_of(inst))[
            self.proj.level(self.proj.parent_of(inst)).index(inst)] if not inst.bridge else None)
        size_lay.addWidget(cb, 1)

    def _show_bridge(self, inst):
        proj = self.proj
        self._filling = True
        self.br_title.setText(inst.name)
        self.br_chip.setText("cmd_seq" if inst.sequencer else tr("bridge"))
        self.br_chip.setProperty("state", "ok")
        theme.repolish(self.br_chip)
        self.br_sub.setText(tr("SUBSYSTEM · COMMAND SEQUENCER") if inst.sequencer else tr("SUBSYSTEM · BRIDGE"))
        self._fill_common(inst, self.br_name, self.br_base, self.br_lock, self.br_size)
        self.br_kind.setCurrentIndex(max(0, self.br_kind.findData(inst.kind or "")))
        self.br_ownw.setCurrentIndex(max(0, self.br_ownw.findData(inst.self_window)))
        self.br_ownw.setEnabled(not inst.sequencer)
        self.br_ownw.setToolTip(tr("A command sequencer's own window is its 64 KB register space") if inst.sequencer
                                else tr("Space at the start of the window for the subsystem itself; its slaves are placed after it"))
        self.br_seq.setVisible(inst.sequencer)
        if inst.sequencer:
            st = dict(cmdseq.DEFAULTS, **{k: int(v) for k, v in (inst.seq or {}).items() if k in cmdseq.DEFAULTS})
            for k, sp in self.br_spin.items():
                sp.setValue(st[k])
            self.br_seq_info.setText(tr("{0} instructions · D-mem {1} words × 2 banks").format(1 << st["IMEM_AW"], 1 << st["DMEM_AW"]))
        w = A.window_of(proj, inst)
        rows = [(tr("Range"), f"{hex32(inst.base)} – {hex32(inst.base + w - 1)}", size_text(w))]
        if inst.self_window:
            rows.append((tr("Registers") if inst.sequencer else tr("Own window"),
                         f"{hex32(inst.base)} – {hex32(inst.base + inst.self_window - 1)}", size_text(inst.self_window)))
        rows.append((tr("Forwarded"), f"{hex32(inst.base + inst.self_window)} – {hex32(inst.base + w - 1)}",
                     tr("1 slave") if len(inst.children) == 1 else tr("{0} slaves").format(len(inst.children))))
        self.br_addr.set_rows(rows)
        own = self.conn_name(inst) if inst.children else ""
        if not own:
            down = tr("— (nothing behind it yet)")
        elif A.has_xbar(proj, inst):
            down = f"M0 · {A.xbar_module(proj, inst)}"
        else:
            down = tr("direct to {0}").format(inst.children[0].name)
        self.br_ports.set_rows([(tr("Slave"), self._upper(inst)), (tr("Master"), down)])
        self.br_own.setEnabled(bool(own))
        self.br_hdl.setEnabled(inst.sequencer)
        self._filling = False

    def _show_slave(self, inst):
        proj = self.proj
        self._filling = True
        ip = proj.get_ip(inst.ip) if inst.ip else None
        regs = proj.definition_of(inst) if ip is not None else None
        self.sl_title.setText(inst.name)
        if inst.external:
            self.sl_chip.setText(tr("external"))
            self.sl_sub.setText(tr("SLAVE · EXTERNAL"))
        else:
            self.sl_chip.setText(f"{inst.ip} {ip.version}".strip() if ip is not None else inst.ip)
            self.sl_sub.setText(tr("SLAVE · IP"))
        self.sl_chip.setProperty("state", "accent")
        theme.repolish(self.sl_chip)
        self._fill_common(inst, self.sl_name, self.sl_base, self.sl_lock, self.sl_size)
        self.sl_span_lbl.setVisible(inst.external)
        self.sl_span.setVisible(inst.external)
        self.sl_span.setText(f"{inst.span:#x}" if inst.external else "")
        w = A.window_of(proj, inst)
        rows = [(tr("Range"), f"{hex32(inst.base)} – {hex32(inst.base + w - 1)}", size_text(w))]
        if ip is not None:
            rows.append((tr("Registers"), str(len(regs.registers))))
        elif not inst.external:
            rows.append((tr("IP"), tr("{0} (not in the project)").format(inst.ip)))
        self.sl_addr.set_rows(rows)
        self.sl_port.set_rows([(tr("Slave"), self._upper(inst))])
        self._show_ip_settings(inst, ip)
        self.sl_regs.setEnabled(ip is not None)
        self.sl_hdl.setEnabled(not inst.external)
        self._filling = False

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
