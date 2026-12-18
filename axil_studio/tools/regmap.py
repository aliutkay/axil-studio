"""Register Map Editor: the registers of one IP, their bit fields, data types and value meanings.

The register map has no address: an IP is placed (any number of times) in the Address Map
Editor. Maps are kept as IP definitions in the project (with their full register spec so the
HDL Generator can generate their slave), in .regspec.json files or in IP libraries.
Every place in the studio that edits a register map opens this tool.
"""

import copy
import json
import os
import re

from PySide6.QtCore import QMimeData, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QBrush, QColor, QDrag, QFontMetrics, QKeySequence, QPainter, QPen, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog,
                               QFormLayout, QFrame, QHBoxLayout, QHeaderView, QLabel,
                               QInputDialog, QLineEdit, QMenu, QMessageBox, QPlainTextEdit, QScrollArea,
                               QSizePolicy, QSplitter, QStackedWidget,
                               QTableWidget, QTableWidgetItem, QToolButton, QToolTip, QTreeWidget, QTreeWidgetItem,
                               QVBoxLayout, QWidget)

from axil_studio.core import axilgen as G
from axil_studio.core import numfmt as N
from axil_studio.core import portparse as PP
from axil_studio.core import hdlspec as H
from axil_studio.core import regmap_xlsx
from axil_studio.core import ipwrap as W
from axil_studio.core import regtemplate as T
from axil_studio.core import sources as SRC
from axil_studio.tools import ip_editor as IE
from axil_studio.tools.ip_editor import IpSteps, is_ip_definition
from axil_studio.history import History
from axil_studio import ROOT, theme, ui
from axil_studio.dialogs import KIND_SHORT, FieldDialog, FormDialog, RegDialog, ValueDialog, mono_edit
from axil_studio.tools.base import ToolPage
from axil_studio.core.model import KIND_READS, KIND_WRITES, EnumValue, single_line
from axil_studio.i18n import tr

SPEC_FILTER = tr("Register spec (*.regspec.json);;JSON (*.json);;All files (*)")
ROLE = Qt.ItemDataRole.UserRole
UNPLACED_MIME = "application/x-axil-unplaced-fields"     # drag data: indexes into spec.unplaced
PLACED_MIME = "application/x-axil-placed-field"          # drag data: "<register>\n<field>"
# field tree columns
C_NAME, C_BITS, C_KIND, C_TYPE, C_RESET, C_VALUES, C_PORT, C_DESC, C_ACT = range(9)


# ============================================================================ read-only register map tree
def regmap_tree():
    """Register / bit field overview (IP Library)."""
    tree = QTreeWidget()
    tree.setHeaderLabels([tr("Register / bit field"), tr("Offset / bits"), tr("Type"), tr("Data type"), tr("Description")])
    tree.setUniformRowHeights(True)
    tree.header().setStretchLastSection(True)
    return tree


def fill_regmap_tree(tree, ip):
    tree.clear()
    if ip is None:
        return
    mono = theme.mono_font()
    muted = theme.manager().color("muted")
    for reg in ip.registers:
        it = QTreeWidgetItem([reg.name, f"0x{reg.offset:02X}", reg.access, "", single_line(reg.desc)])
        it.setFont(1, mono)
        bf = it.font(0)
        bf.setBold(True)
        it.setFont(0, bf)
        for f in sorted(reg.fields, key=lambda f: -f.lsb):
            ch = QTreeWidgetItem([f.name, f.bits, f.kind or reg.access, N.label(f.fmt, f.width),
                                  single_line(f.desc) + (tr("  ({0} value meanings)").format(len(f.values)) if f.values else "")])
            ch.setFont(1, mono)
            ch.setForeground(3, muted)
            it.addChild(ch)
        tree.addTopLevelItem(it)
    for c in range(4):
        tree.resizeColumnToContents(c)


# ============================================================================ 32-bit field map
class BitMap(QWidget):
    """The register's 32 bits, MSB on the left: every bit numbered, fields coloured by kind,
    unused bits hatched. Click selects a field, double-click edits it; double-click on a free
    bit adds a field there."""

    fieldClicked = Signal(str)
    fieldActivated = Signal(str)
    freeBitActivated = Signal(int)
    unplacedDropped = Signal(list, int)     # unplaced field indexes, lsb of the first one
    fieldMoved = Signal(str, int)           # a placed field dragged to a new lsb

    TOP = 18      # bit-number row
    BOTTOM = 16   # legend row

    def __init__(self):
        super().__init__()
        self.reg = None
        self.selected = None
        self.drop = None                    # (lsb, width, fits) while fields are dragged over
        self._press = None                  # (position, field name, grab offset) of a possible drag
        self.widths_of = lambda indexes: []
        self.setMinimumHeight(76)
        self.setMouseTracking(True)
        self.setAcceptDrops(True)

    def set_register(self, reg, selected=None):
        self.reg, self.selected = reg, selected
        self.update()

    def _geom(self):
        r = QRectF(self.rect()).adjusted(1, self.TOP, -1, -self.BOTTOM)
        return r, r.width() / 32

    def _bit_at(self, x):
        r, cell = self._geom()
        i = int((x - r.left()) // cell)
        return 31 - i if 0 <= i < 32 else None

    def _field_at(self, bit):
        if self.reg is None or bit is None:
            return None
        return next((f for f in self.reg.fields if f.lsb <= bit <= f.msb), None)

    def paintEvent(self, _):
        t = theme.manager().tokens
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r, cell = self._geom()
        num_font = theme.mono_font()
        num_font.setPixelSize(max(8, min(11, int(cell * 0.55))))
        p.setFont(num_font)
        used = set()
        for f in (self.reg.fields if self.reg else []):
            used.update(range(max(0, f.lsb), min(31, f.msb) + 1))
        hatch = QColor(t["muted"])
        hatch.setAlpha(110)
        for i in range(32):
            b = 31 - i
            x = r.left() + i * cell
            # number above every bit; byte boundaries stronger
            p.setPen(QColor(t["text"] if b % 8 == 7 or b == 0 else t["muted"]))
            p.drawText(QRectF(x, 0, cell, self.TOP - 2), Qt.AlignmentFlag.AlignCenter, str(b))
            if b in used:
                continue
            box = QRectF(x + 1.5, r.top(), cell - 3, r.height())
            p.setPen(QPen(QColor(t["border"]), 1, Qt.PenStyle.DashLine))
            p.setBrush(QColor(t["surface"]))
            p.drawRoundedRect(box, 3, 3)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QBrush(hatch, Qt.BrushStyle.BDiagPattern))
            p.drawRoundedRect(box, 3, 3)
        # byte separators
        p.setPen(QPen(QColor(t["border"]), 1))
        for k in (1, 2, 3):
            x = r.left() + k * 8 * cell
            p.drawLine(int(x), int(r.top() - 2), int(x), int(r.bottom() + 2))
        if self.reg is None:
            return
        name_font = self.font()
        name_font.setPixelSize(11)
        name_font.setBold(True)
        for f in self.reg.fields:
            if not (0 <= f.lsb <= 31 and f.msb <= 31):
                continue
            x0 = r.left() + (31 - f.msb) * cell
            box = QRectF(x0 + 1.5, r.top(), f.width * cell - 3, r.height())
            fill = theme.kind_color(f.kind)
            p.setBrush(QColor(fill))
            sel = f.name == self.selected
            p.setPen(QPen(QColor(t["text"]), 2.5) if sel else Qt.PenStyle.NoPen)
            p.drawRoundedRect(box, 4, 4)
            if box.width() > 16:
                p.setPen(QColor(theme.ink_on(fill)))
                p.setFont(name_font)
                text = p.fontMetrics().elidedText(f.name, Qt.TextElideMode.ElideRight, int(box.width() - 6))
                p.drawText(box, Qt.AlignmentFlag.AlignCenter, text)
        if self.drop is not None:            # where the dragged fields would land
            lsb, width, fits = self.drop
            x0 = r.left() + (31 - min(31, lsb + width - 1)) * cell
            box = QRectF(x0 + 1, r.top() - 1, min(width, 32) * cell - 2, r.height() + 2)
            c = QColor(t["success"] if fits else t["danger"])
            p.setPen(QPen(c, 2, Qt.PenStyle.DashLine))
            c.setAlpha(60)
            p.setBrush(c)
            p.drawRoundedRect(box, 4, 4)
        small = theme.mono_font()
        small.setPixelSize(10)
        p.setFont(small)
        p.setPen(QColor(t["muted"]))
        free = 32 - len(used)
        p.drawText(QRectF(r.left(), r.bottom() + 2, r.width(), self.BOTTOM - 2), Qt.AlignmentFlag.AlignRight,
                   tr("{0} bits unused").format(free))

    def mouseMoveEvent(self, ev):
        if self._press and ev.buttons() & Qt.MouseButton.LeftButton:
            pos, name, offset = self._press
            if (ev.position() - pos).manhattanLength() >= QApplication.startDragDistance():
                self._press = None
                self._drag_field(name, offset)
                return
        bit = self._bit_at(ev.position().x())
        f = self._field_at(bit)
        if bit is None:
            QToolTip.hideText()
            return
        tip = (tr("{0} {1} · {2} · {3}\n{4}\nDrag: move to other bits or drop on the unplaced list").format(f.name, f.bits, f.kind, N.label(f.fmt, f.width), single_line(f.desc)) if f
               else tr("Bit {0} unused\nDouble-click: new bit field at this bit").format(bit))
        QToolTip.showText(ev.globalPosition().toPoint(), tip.strip(), self)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def mousePressEvent(self, ev):
        bit = self._bit_at(ev.position().x())
        f = self._field_at(bit)
        self._press = None
        if f:
            self.fieldClicked.emit(f.name)
            if ev.button() == Qt.MouseButton.LeftButton:
                self._press = (ev.position(), f.name, bit - f.lsb)

    def mouseReleaseEvent(self, ev):
        self._press = None

    def _drag_field(self, name, offset):
        """Drag a placed field: onto another bit position here, or onto the unplaced list."""
        md = QMimeData()
        md.setData(PLACED_MIME, f"{self.reg.name}\n{name}".encode())
        self._grab = offset
        drag = QDrag(self)
        drag.setMimeData(md)
        drag.exec(Qt.DropAction.MoveAction)
        self._grab = 0

    def mouseDoubleClickEvent(self, ev):
        bit = self._bit_at(ev.position().x())
        f = self._field_at(bit)
        if f:
            self.fieldActivated.emit(f.name)
        elif bit is not None and self.reg is not None:
            self.freeBitActivated.emit(bit)

    # ---- dropping unplaced fields / moving placed ones
    def _dragged(self, ev):
        """("unplaced", [indexes]) | ("placed", field) | None"""
        md = ev.mimeData()
        if self.reg is None:
            return None
        if md.hasFormat(UNPLACED_MIME):
            return "unplaced", [int(x) for x in bytes(md.data(UNPLACED_MIME)).decode().split(",") if x]
        if md.hasFormat(PLACED_MIME):
            reg, name = bytes(md.data(PLACED_MIME)).decode().split("\n", 1)
            f = next((x for x in self.reg.fields if x.name == name), None) if reg == self.reg.name else None
            return ("placed", f) if f else None
        return None

    def _landing(self, ev, what):
        """(lsb, width, fits). Unplaced fields: side by side, centred on the cursor bit. A placed
        field keeps the bit it was grabbed by under the cursor; its own bits count as free."""
        kind, data = what
        bit = self._bit_at(ev.position().x())
        bit = 0 if bit is None else bit
        if kind == "placed":
            total, start = data.width, bit - getattr(self, "_grab", 0)
            others = [f for f in self.reg.fields if f is not data]
        else:
            total = sum(self.widths_of(data))
            start, others = bit - (total - 1) // 2, self.reg.fields
        lsb = max(0, min(start, 32 - total)) if total <= 32 else 0
        used = 0
        for f in others:
            used |= f.mask
        fits = 0 < total <= 32 and not used & (((1 << total) - 1) << lsb)
        return lsb, total, fits

    def dragEnterEvent(self, ev):
        if self._dragged(ev) is not None:
            ev.acceptProposedAction()

    def dragMoveEvent(self, ev):
        what = self._dragged(ev)
        if what is None:
            return
        self.drop = self._landing(ev, what)
        self.update()
        ev.acceptProposedAction()

    def dragLeaveEvent(self, ev):
        self.drop = None
        self.update()

    def dropEvent(self, ev):
        what = self._dragged(ev)
        self.drop = None
        self.update()
        if what is None:
            return
        lsb, _total, fits = self._landing(ev, what)
        ev.acceptProposedAction()
        if what[0] == "placed":
            if fits and lsb != what[1].lsb:
                self.fieldMoved.emit(what[1].name, lsb)
        else:
            self.unplacedDropped.emit(what[1], lsb)


TAIL_ROLE = Qt.ItemDataRole.UserRole + 7
TAIL_SPACE = 56     # empty, inert row at the end of the lists: room to drop below the last entry


def add_tail_space(tree, height=TAIL_SPACE):
    """An empty row at the end of a list (no data, not selectable): however full the list is,
    scrolling down leaves free room to drop fields. It is not painted (see TailRowTree)."""
    it = QTreeWidgetItem([""])
    it.setFlags(Qt.ItemFlag.NoItemFlags)
    it.setSizeHint(0, QSize(10, height))
    it.setData(0, TAIL_ROLE, True)
    tree.addTopLevelItem(it)
    it.setFirstColumnSpanned(True)
    return it


class TailRowTree(QTreeWidget):
    """Tree that leaves its tail space row unpainted, like the empty area below the rows."""

    def drawRow(self, painter, option, index):
        if index.data(TAIL_ROLE):
            return
        super().drawRow(painter, option, index)


def real_items(tree):
    """Top-level items that stand for something (the tail space row has no data)."""
    return [tree.topLevelItem(i) for i in range(tree.topLevelItemCount())
            if tree.topLevelItem(i).data(0, ROLE) is not None]


class FieldsTree(TailRowTree):
    """Bit fields of the selected register. A field row can be dragged onto the bit map (new bits),
    the unplaced list or another register; unplaced fields dropped here go to its first free bits."""

    unplacedDropped = Signal(list)
    dragStarted = Signal(str)               # field name (lets the bit map centre it under the cursor)

    def __init__(self):
        super().__init__()
        self.reg_name = ""                  # register shown (set by the editor)
        self.setAcceptDrops(True)
        self.viewport().setAcceptDrops(True)
        self.setDragEnabled(True)
        self.setDragDropMode(QAbstractItemView.DragDropMode.DragDrop)

    def mimeTypes(self):
        return [PLACED_MIME]

    def mimeData(self, items):
        key = next((it.data(0, ROLE) for it in items if it.data(0, ROLE) and it.data(0, ROLE)[0] == "field"), None)
        if key is None:
            return None
        self.dragStarted.emit(key[1])
        md = QMimeData()
        md.setData(PLACED_MIME, f"{self.reg_name}\n{key[1]}".encode())
        return md

    def dragEnterEvent(self, ev):
        if ev.mimeData().hasFormat(UNPLACED_MIME):
            ev.acceptProposedAction()
        else:
            ev.ignore()

    def dragMoveEvent(self, ev):
        if ev.mimeData().hasFormat(UNPLACED_MIME):
            ev.acceptProposedAction()
        else:
            ev.ignore()

    def dropEvent(self, ev):
        md = ev.mimeData()
        if not md.hasFormat(UNPLACED_MIME):
            return ev.ignore()
        ev.acceptProposedAction()
        self.unplacedDropped.emit([int(x) for x in bytes(md.data(UNPLACED_MIME)).decode().split(",") if x])


class RegTree(TailRowTree):
    """Register list that also takes bit fields: unplaced ones dropped on a register go into it,
    below the registers they make new registers; a placed field dropped on another register moves
    there (below the registers: into a new register)."""

    unplacedDropped = Signal(list, object)  # unplaced field indexes, register name or None
    placedDropped = Signal(str, str, object)  # from register, field, to register name or None

    def __init__(self):
        super().__init__()
        self.setAcceptDrops(True)
        self.viewport().setAcceptDrops(True)

    @staticmethod
    def _what(ev):
        md = ev.mimeData()
        if md.hasFormat(UNPLACED_MIME):
            return "unplaced", [int(x) for x in bytes(md.data(UNPLACED_MIME)).decode().split(",") if x]
        if md.hasFormat(PLACED_MIME):
            return "placed", bytes(md.data(PLACED_MIME)).decode().split("\n", 1)
        return None

    def dragEnterEvent(self, ev):
        if self._what(ev) is not None:
            ev.acceptProposedAction()

    def dragMoveEvent(self, ev):
        if self._what(ev) is not None:
            ev.acceptProposedAction()

    def dropEvent(self, ev):
        what = self._what(ev)
        if what is None:
            return
        it = self.itemAt(ev.position().toPoint())
        target = it.data(0, ROLE) if it else None
        ev.acceptProposedAction()
        if what[0] == "unplaced":
            self.unplacedDropped.emit(what[1], target)
        elif target != what[1][0]:
            self.placedDropped.emit(what[1][0], what[1][1], target)


class UnplacedTree(TailRowTree):
    """Bit fields that are not in a register yet; drag them onto the bit map or a register. A
    placed field dragged here from the bit map is taken out of its register."""

    deleteRequested = Signal()
    placedDropped = Signal(str, str)        # register, field

    def __init__(self):
        super().__init__()
        self.setHeaderLabels([tr("Bit field"), "Bit", tr("Type"), tr("Source"), ""])
        self.setRootIsDecorated(False)
        self.setUniformRowHeights(True)
        self.setAlternatingRowColors(True)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.viewport().setAcceptDrops(True)
        self.setDragDropMode(QAbstractItemView.DragDropMode.DragDrop)
        h = self.header()
        for c in (0, 1, 2):
            h.setSectionResizeMode(c, QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        ui.actions_column(h, 4)
        self.setToolTip(tr("Drag onto the bit map or a register (several can be selected); dropping on the empty part of the register list makes a new register. Delete: delete"))

    def mimeTypes(self):
        return [UNPLACED_MIME]

    def mimeData(self, items):
        md = QMimeData()
        idx = sorted(it.data(0, ROLE) for it in items if it.data(0, ROLE) is not None)
        md.setData(UNPLACED_MIME, ",".join(str(i) for i in idx).encode())
        return md

    def keyPressEvent(self, ev):
        if ev.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            self.deleteRequested.emit()
        else:
            super().keyPressEvent(ev)

    # only placed fields are dropped here (the list itself is not reordered)
    def dragEnterEvent(self, ev):
        if ev.mimeData().hasFormat(PLACED_MIME):
            ev.acceptProposedAction()
        else:
            ev.ignore()

    def dragMoveEvent(self, ev):
        if ev.mimeData().hasFormat(PLACED_MIME):
            ev.acceptProposedAction()
        else:
            ev.ignore()

    def dropEvent(self, ev):
        if not ev.mimeData().hasFormat(PLACED_MIME):
            return ev.ignore()
        reg, name = bytes(ev.mimeData().data(PLACED_MIME)).decode().split("\n", 1)
        ev.acceptProposedAction()
        self.placedDropped.emit(reg, name)


# ============================================================================ composite block dialogs
class AddBlockDialog(FormDialog):
    """Choose a composite block from an open IP Library (linked or embedded) or a .regspec.json file."""

    def __init__(self, parent, libraries, start_dir, spec_filter, taken_names):
        self.libraries = [(lib, e) for lib in (libraries or []) for e in lib.entries]
        self.start_dir = start_dir
        self.spec_filter = spec_filter
        self.taken_names = {n.lower() for n in (taken_names or ())}
        self._val_edits = {}
        super().__init__(parent, tr("Add block"), 520)

    def build(self):
        from PySide6.QtWidgets import QButtonGroup, QRadioButton
        src_row = QWidget()
        sh = QHBoxLayout(src_row)
        sh.setContentsMargins(0, 0, 0, 0)
        sh.setSpacing(12)
        self.rb_lib = QRadioButton(tr("IP Library"))
        self.rb_file = QRadioButton(tr("File (.regspec.json)"))
        grp = QButtonGroup(src_row)
        grp.addButton(self.rb_lib)
        grp.addButton(self.rb_file)
        sh.addWidget(self.rb_lib)
        sh.addWidget(self.rb_file)
        sh.addStretch(1)
        self.form.addRow(tr("Source"), src_row)

        self.lib_cb = QComboBox()
        for lib, entry in self.libraries:
            self.lib_cb.addItem(f"{lib.name}  ·  {entry.name}  v{entry.version}", (lib, entry))
        self.form.addRow(tr("Library IP"), self.lib_cb)

        file_row = QWidget()
        fh = QHBoxLayout(file_row)
        fh.setContentsMargins(0, 0, 0, 0)
        fh.setSpacing(6)
        self.file_ed = QLineEdit()
        self.file_ed.setProperty("mono", "true")
        self.browse_btn = ui.button(tr("Browse…"), None, None, self._browse)
        fh.addWidget(self.file_ed, 1)
        fh.addWidget(self.browse_btn)
        self.file_row = file_row
        self.form.addRow(tr("File"), file_row)

        self.name_ed = mono_edit("")
        self.row(tr("Block name"), self.name_ed, tr("prefix of regs & ports"))
        self.base_ed = mono_edit("")
        self.base_ed.setPlaceholderText("Auto")
        self.row(tr("Base offset"), self.base_ed, tr("empty = aligned automatically"))

        self.embed_cb = QCheckBox(tr("Embed self-contained copy (detached)"))
        self.embed_cb.setToolTip(tr("Unchecked: keeps linked to the IP library; checked: embeds a standalone snapshot inside this IP"))
        self.extra.addWidget(self.embed_cb)

        self.vals_title = ui.label(tr("PARAMETERS"), "section")
        self.extra.addWidget(self.vals_title)
        self.vals_box = QWidget()
        self.vals_form = QFormLayout(self.vals_box)
        self.vals_form.setContentsMargins(0, 0, 0, 0)
        self.vals_form.setHorizontalSpacing(12)
        self.vals_form.setVerticalSpacing(6)
        self.extra.addWidget(self.vals_box)

        has_lib = bool(self.libraries)
        self.rb_lib.setEnabled(has_lib)
        self.rb_lib.setChecked(has_lib)
        self.rb_file.setChecked(not has_lib)
        self.rb_lib.toggled.connect(self._sync_mode)
        self.lib_cb.currentIndexChanged.connect(self._sync_target)
        self.file_ed.textChanged.connect(self._sync_target)
        self._sync_mode()

    def _browse(self):
        path, _ = QFileDialog.getOpenFileName(self, tr("Import block: saved register map"),
                                              self.start_dir, self.spec_filter)
        if path:
            self.file_ed.setText(path)

    def _unique_name(self, raw):
        stem = re.sub(r"_regs$", "", str(raw or "blk"), flags=re.I)
        stem = re.sub(r"\W", "_", stem).lower() or "blk"
        n, k = stem, 2
        while n in self.taken_names:
            n, k = f"{stem}{k}", k + 1
        return n

    def _current_dict(self):
        if self.rb_lib.isChecked():
            data = self.lib_cb.currentData()
            return data[1].regspec if data else None
        path = self.file_ed.text().strip()
        if not path or not os.path.isfile(path):
            return None
        try:
            with open(path, encoding="utf-8") as fh:
                return json.load(fh)
        except (OSError, ValueError):
            return None

    def _sync_mode(self):
        is_lib = self.rb_lib.isChecked()
        for w, vis in ((self.lib_cb, is_lib), (self.embed_cb, is_lib), (self.file_row, not is_lib)):
            w.setVisible(vis)
            lbl = self.form.labelForField(w)
            if lbl is not None:
                lbl.setVisible(vis)
        self._sync_target()

    def _sync_target(self):
        d = self._current_dict()
        if self.rb_lib.isChecked() and self.lib_cb.currentData():
            self.name_ed.setText(self._unique_name(self.lib_cb.currentData()[1].name))
        elif not self.rb_lib.isChecked() and self.file_ed.text().strip():
            stem = (d or {}).get("module") or os.path.basename(self.file_ed.text().strip()).split(".")[0]
            self.name_ed.setText(self._unique_name(stem))
        while self.vals_form.rowCount():
            self.vals_form.removeRow(0)
        self._val_edits = {}
        try:
            params = T.parameters(d) if isinstance(d, dict) else []
        except G.SpecError:
            params = []
        self.vals_title.setVisible(bool(params))
        self.vals_box.setVisible(bool(params))
        for p in params:
            ed = mono_edit(str(p.get("default", "")))
            ed.setToolTip(str(p.get("desc") or ""))
            self.vals_form.addRow(p["name"], ed)
            self._val_edits[p["name"]] = (ed, p)

    def apply(self):
        name = self.name_ed.text().strip()
        if not name or not T._NAME.match(name):
            raise ValueError(tr("Block name must start with a letter and use only letters, digits and _"))
        if name.lower() in self.taken_names:
            raise ValueError(tr("Block '{0}' is already present").format(name))
        base = self.base_ed.text().strip()
        if base and base.lower() != "auto":
            try:
                v = int(base, 0)
            except ValueError:
                raise ValueError(tr("Base offset must be a number or empty for Auto")) from None
            if v < 0:
                raise ValueError(tr("Base offset must be >= 0"))
            base = f"0x{v:04X}"
        else:
            base = ""
        values = {}
        for pname, (ed, p) in self._val_edits.items():
            txt = ed.text().strip()
            if txt and txt != str(p.get("default", "")):
                try:
                    values[pname] = int(txt, 0)
                except ValueError:
                    values[pname] = txt
        if self.rb_lib.isChecked():
            data = self.lib_cb.currentData()
            if not data:
                raise ValueError(tr("Select an IP from a library"))
            lib, entry = data
            return ("library", lib, entry, name, base, self.embed_cb.isChecked(), values)
        path = self.file_ed.text().strip()
        if not path or not os.path.isfile(path):
            raise ValueError(tr("Choose an existing .regspec.json file"))
        return ("file", path, None, name, base, False, values)

    @classmethod
    def ask_block(cls, parent, libraries, start_dir, spec_filter, taken_names):
        return cls.ask(parent, libraries, start_dir, spec_filter, taken_names)


class BlockValuesDialog(FormDialog):
    """Edit parameter overrides of a composite block."""

    def __init__(self, parent, title, params, cur_values):
        self.params = params
        self.cur_values = dict(cur_values or {})
        self._edits = {}
        super().__init__(parent, title, 440)

    def build(self):
        for p in self.params:
            val = self.cur_values.get(p["name"], p.get("default", ""))
            ed = self.row(p["name"], mono_edit(str(val)), p.get("desc") or "")
            self._edits[p["name"]] = ed

    def apply(self):
        out = {}
        for name, ed in self._edits.items():
            txt = ed.text().strip()
            if txt != "":
                try:
                    out[name] = int(txt, 0)
                except ValueError:
                    out[name] = txt
        return out


class ValueTable(QTableWidget):
    """Value descriptions of one bit field: Hex | Binary | <data type> | Okunursa | Yazılırsa,
    plus an "add" row. Double-click edits, Delete removes, the last row adds."""

    editRequested = Signal(int)
    deleteRequested = Signal(int)
    addRequested = Signal()

    def __init__(self, f):
        super().__init__()
        self.f = f
        self.reads = KIND_READS.get(f.kind, True)
        self.writes = KIND_WRITES.get(f.kind, True)
        extra = N.typed_extra(f.fmt, f.width)
        cols = ["Hex", "Binary"] + ([N.label(f.fmt, f.width).replace(tr(" (auto)"), "")] if extra else [])
        self.n_val_cols = len(cols)
        if self.reads:
            cols.append(tr("Meaning when read"))
        if self.writes:
            cols.append(tr("Effect when written"))
        cols.append("")                         # row icons
        self.act_col = len(cols) - 1
        self.setColumnCount(len(cols))
        self.setHorizontalHeaderLabels(cols)
        self.verticalHeader().setVisible(False)
        self.setShowGrid(False)
        self.setAlternatingRowColors(True)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setWordWrap(False)
        hdr = self.horizontalHeader()
        for c in range(self.n_val_cols):
            hdr.setSectionResizeMode(c, QHeaderView.ResizeMode.ResizeToContents)
        for c in range(self.n_val_cols, self.act_col):
            hdr.setSectionResizeMode(c, QHeaderView.ResizeMode.Stretch)
        ui.actions_column(hdr, self.act_col)
        mono = theme.mono_font()
        muted = theme.manager().color("muted")
        self.values = sorted(f.values, key=lambda e: e.value)
        self.setRowCount(len(self.values) + 1)
        for row, e in enumerate(self.values):
            texts = N.triple(e.value, f.width, f.fmt)
            if self.reads:
                texts.append(e.read.replace("\n", " ") or "—")
            if self.writes:
                texts.append(e.write.replace("\n", " ") or "—")
            for col, text in enumerate(texts):
                it = QTableWidgetItem(text)
                if col < self.n_val_cols:
                    it.setFont(mono)
                if text == "—":
                    it.setForeground(muted)
                it.setToolTip(tr("Double-click: edit · Delete: delete"))
                self.setItem(row, col, it)
            ui.table_row_actions(self, row, self.act_col, lambda *_, v=e.value: self.editRequested.emit(v),
                                 lambda *_, v=e.value: self.deleteRequested.emit(v),
                                 edit_tip=tr("Edit value meaning"), delete_tip=tr("Delete value meaning"))
        add = QTableWidgetItem(tr("+ add value meaning"))
        add.setForeground(theme.manager().color("accent"))
        add.setFlags(Qt.ItemFlag.ItemIsEnabled)
        self.setItem(len(self.values), 0, add)
        self.setSpan(len(self.values), 0, 1, len(cols))
        self.cellClicked.connect(self._clicked)
        self.cellDoubleClicked.connect(self._double)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._menu)
        self.resizeRowsToContents()

    def fitted_height(self):
        h = self.horizontalHeader().sizeHint().height()
        h += sum(self.rowHeight(r) for r in range(self.rowCount()))
        return h + 2 * self.frameWidth() + 2

    def _value_at(self, row):
        return self.values[row].value if 0 <= row < len(self.values) else None

    def _clicked(self, row, _col):
        if row == len(self.values):
            self.addRequested.emit()

    def _double(self, row, _col):
        v = self._value_at(row)
        if v is not None:
            self.editRequested.emit(v)

    def keyPressEvent(self, ev):
        v = self._value_at(self.currentRow())
        if v is not None and ev.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            self.deleteRequested.emit(v)
        elif v is not None and ev.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.editRequested.emit(v)
        else:
            super().keyPressEvent(ev)

    def _menu(self, pos):
        row = self.rowAt(pos.y())
        v = self._value_at(row)
        m = QMenu(self)
        if v is not None:
            m.addAction(tr("Edit"), lambda: self.editRequested.emit(v))
            m.addAction(tr("Delete"), lambda: self.deleteRequested.emit(v))
            m.addSeparator()
        m.addAction(tr("Add value meaning"), self.addRequested.emit)
        m.exec(self.viewport().mapToGlobal(pos))

    def wheelEvent(self, ev):
        ev.ignore()   # let the field tree scroll


def small_button(text, slot, tip=None, variant="ghost", icon=None):
    return ui.button(text, icon, variant, slot, tip)


def value_fmt(f):
    """Format used for listing a field's value meanings (enum would just repeat the meaning)."""
    return "hex" if N.split(f.fmt, f.width)[0] == "enum" else f.fmt


class RegMapEditorPage(ToolPage):
    tool_id = "regmap"
    title = "Register Map Editor"
    short_title = "Register Map Editor"
    subtitle = tr("Define the registers, bit fields, access types and value encodings of an AXI4-Lite IP.")
    description = tr("Register map design for AXI4-Lite IPs: registers, bit fields, access types, reset values and value encodings, with port import from Verilog and VHDL and Excel export.")
    icon_name = "regmap"
    hub_text = tr("Registers and bit fields of an IP")

    def __init__(self, ctx, parent=None):
        super().__init__(ctx, parent)
        self.spec = G.ModuleSpec()
        self._spec_win = None           # read-only Spec window (show_spec)
        self.history = History()        # undo / redo of the register map being edited
        # where "Kaydet" writes: ("project", ip name) | ("library", library name) | ("file", path);
        # ("other", label) / None: not saved anywhere yet, "Kaydet" asks
        self.origin = None
        self.source_lib = ""        # library the map came from (the IP's source when put in the project)
        self.outdir = None
        self.dirty = False
        self._loading = False
        self.fixed_hdl = ""         # the open project IP brings its own HDL: why its structure is locked
        self.template = None        # the open IP definition (register map template dict), None: a plain map
        self._layout = []           # blocks of a composite IP (ipwrap.compose): [{name, base, size, ...}]
        self._mirrors = {}          # {(register, field): "BLOCK.REG.FIELD"} added since the last split
        self._elab_failed = False   # True when _elaborated fell back to empty registers on an error
        self._struct = []           # widgets that change the register structure (off while locked)

        # ---- header: where the map lives + main action
        self.origin_pill = self.header.add_right(ui.Pill(""))
        self.header.add_right(ui.button(tr("Save as…"), "saveas", "ghost", lambda: self.save_as(),
                                        tr("Choose where to save: project, IP library or .regspec.json file")))
        self.save_btn = self.header.add_right(ui.button(tr("Save"), "save", "primary", self.save,
                                                        tr("Save to where it was last saved (project / library / file); asks the first time (Ctrl+Shift+S)")))

        # ---- action bar: every command visible
        bar = self.header       # the tool's commands sit in the top bar
        bar.add(tr("New IP…"), "file", self.new_ip,
                tr("Start an IP from its VHDL core (or a register map only); AXIL Studio generates the AXI wrapper"))
        bar.add(tr("Open IP…"), "library", self.choose_ip, tr("Open an IP of the project or of a library (IP Library)"))
        bar.sep()
        bar.add(tr("Show HDL"), "generator", self.open_in_hdl_generator, tr("The slave of this IP in the HDL Generator"))
        bar.add("Spec", "file", self.show_spec, tr("Show the HDL spec of this register map (read-only); follows the edits"))
        bar.sep()
        bar.add(tr("Export to Excel…"), "file", self.export_xlsx, tr("Register map (.xlsx)"), regmap_xlsx.available())

        self.lock_banner = ui.label("", "notice", wrap=True)
        self.lock_banner.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.lock_banner.hide()

        split = QSplitter(Qt.Orientation.Horizontal)
        split.setChildrenCollapsible(False)

        # ---- left: IP card + registers card
        left = QWidget()
        left_lay = QVBoxLayout(left)
        left_lay.setContentsMargins(0, 0, 0, 0)
        left_lay.setSpacing(14)
        ipcard = ui.Card(margins=16, spacing=10)
        ipcard.lay.addWidget(ui.label("IP", "section"))
        form = QFormLayout()
        form.setHorizontalSpacing(12)
        form.setVerticalSpacing(8)
        self.name_ed = QLineEdit()
        self.name_ed.setToolTip(tr("IP (module) name: used in the project and in the generated HDL"))
        self.version_ed = QLineEdit()
        self.version_ed.setProperty("mono", "true")
        self.version_ed.setPlaceholderText("1.0.0")
        self.version_ed.setToolTip(tr("IP version: written into the generated files and the IP library (e.g. 1.0.0, 2.1.0-beta)"))
        form.addRow(tr("Name"), self.name_ed)
        form.addRow(tr("Version"), self.version_ed)
        drow = QHBoxLayout()
        drow.setSpacing(6)
        self.desc_lbl = ui.label("", "muted")
        self.desc_lbl.setMinimumWidth(60)
        self.desc_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        drow.addWidget(self.desc_lbl, 1)
        drow.addWidget(small_button(tr("Edit…"), self.edit_desc, tr("Edit the IP description")))
        form.addRow(tr("Description"), drow)
        self.panel_cb = QComboBox()
        self.panel_cb.setEditable(True)
        self.panel_cb.setToolTip(tr("Id of the IP's own interface application, started from the UART-to-AXI Debug Bridge; "
                                    "the list shows the interfaces found (an id that is not installed here can be typed)"))
        self._fill_panel_ids()
        form.addRow(tr("IP interface"), self.panel_cb)
        ipcard.lay.addLayout(form)
        left_lay.addWidget(ipcard)
        self.ipcard, self.left_lay = ipcard, left_lay       # an IP definition shows the card in its Source step

        regs_box = QWidget()
        rl = QVBoxLayout(regs_box)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(10)
        rhead = QHBoxLayout()
        rhead.addWidget(ui.label(tr("REGISTERS"), "section"))
        rhead.addStretch(1)
        self.add_reg_btn = small_button("Register", self.add_reg, tr("New register (Ctrl+R)"), None, "plus")
        self.import_blk_btn = small_button(tr("Import block…"), self.import_block,
                                           tr("Another IP's saved register map as a block of this one (one AXI slave)"),
                                           None, "plus")
        rhead.addWidget(self.import_blk_btn)
        rhead.addWidget(self.add_reg_btn)
        self._struct.append(self.add_reg_btn)
        rl.addLayout(rhead)
        self.search_ed = QLineEdit()
        self.search_ed.setPlaceholderText(tr("Search: register or bit field name / description"))
        self.search_ed.setClearButtonEnabled(True)
        self.search_ed.setToolTip(tr("Matches in bit fields are shown on the register row and highlighted in the field list (Ctrl+K)"))
        self.search_ed.textChanged.connect(lambda *_: self._refresh_regs())
        rl.addWidget(self.search_ed)
        self.reg_tree = RegTree()
        self.reg_tree.setHeaderLabels([tr("Name"), "Offset", tr("Access"), "Strobe", ""])
        self.reg_tree.setRootIsDecorated(False)
        self.reg_tree.setUniformRowHeights(True)
        self.reg_tree.setAlternatingRowColors(True)
        hdr = self.reg_tree.header()
        hdr.setStretchLastSection(False)
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for c, w in ((1, 76), (2, 68), (3, 54)):
            hdr.setSectionResizeMode(c, QHeaderView.ResizeMode.Interactive)
            self.reg_tree.setColumnWidth(c, w)
        ui.actions_column(hdr, 4)
        self.reg_tree.currentItemChanged.connect(lambda *_: self._reg_changed())
        self.reg_tree.itemDoubleClicked.connect(lambda *_: self.edit_reg())
        self.reg_tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.reg_tree.customContextMenuRequested.connect(self._reg_menu)
        self.reg_tree.unplacedDropped.connect(self._drop_on_register)
        self.reg_tree.placedDropped.connect(self._move_to_register)
        rl.addWidget(self.reg_tree, 1)
        rbar = QHBoxLayout()
        rbar.setSpacing(4)
        for b in (small_button("↑", lambda: self.move_reg(-1), tr("Move up (changes the offsets)")),
                  small_button("↓", lambda: self.move_reg(1), tr("Move down (changes the offsets)")),
                  small_button(tr("Renumber"), self.repack, tr("Set the offsets from 0x00 in steps of 4"))):
            rbar.addWidget(b)
            self._struct.append(b)
        rbar.addStretch(1)
        rl.addLayout(rbar)
        regcard = ui.Card(margins=16, spacing=10)
        regcard.lay.addWidget(regs_box, 1)
        left_lay.addWidget(regcard, 1)
        left.setMinimumWidth(320)
        split.addWidget(left)

        # ---- right: the selected register's bit fields (card) above the unplaced bit fields (own card)
        ftab = ui.Card(margins=16, spacing=10)
        fl = ftab.lay
        th = QHBoxLayout()
        col = QVBoxLayout()
        col.setSpacing(2)
        self.reg_title = ui.label("", "cardTitle")
        self.reg_title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.reg_sub = ui.label("", "muted")
        self.reg_sub.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        col.addWidget(self.reg_title)
        col.addWidget(self.reg_sub)
        th.addLayout(col, 1)
        self.add_field_btn = small_button(tr("Bit field"), lambda: self.add_field(), tr("New bit field (Ctrl+F)"), None, "plus")
        th.addWidget(self.add_field_btn, 0, Qt.AlignmentFlag.AlignTop)
        self.reload_btn = small_button(tr("Reload"), lambda: self.registers_from_template(select="b:" + (self._sel_block() or "")),
                                       tr("Read the block's register map file again"))
        self.reload_btn.hide()
        th.addWidget(self.reload_btn, 0, Qt.AlignmentFlag.AlignTop)
        self._struct.append(self.add_field_btn)
        fl.addLayout(th)
        self.block_bar = QWidget()          # the selected block (prototype): base offset, figures, field map
        bpl = QVBoxLayout(self.block_bar)
        bpl.setContentsMargins(0, 0, 0, 0)
        bpl.setSpacing(12)
        bar = QFrame()
        bar.setObjectName("BlockBar")
        bb = QHBoxLayout(bar)
        bb.setContentsMargins(10, 6, 10, 6)
        bb.setSpacing(8)
        bb.addWidget(ui.label(tr("Base offset"), "muted"))
        self.blk_base_ed = QLineEdit()
        self.blk_base_ed.setFixedWidth(84)
        self.blk_base_ed.setProperty("mono", "true")
        self.blk_base_ed.setToolTip(tr("Base offset of the block (Auto: aligned to its size)"))
        self.blk_base_ed.editingFinished.connect(lambda: self._sel_block() and self.set_block_base(
            self._sel_block(), self.blk_base_ed.text()))
        bb.addWidget(self.blk_base_ed)
        self.blk_auto_btn = QToolButton()
        self.blk_auto_btn.setText("Auto")
        self.blk_auto_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.blk_auto_btn.clicked.connect(lambda: self._sel_block() and self.set_block_base(self._sel_block(), ""))
        bb.addWidget(self.blk_auto_btn)
        bb.addSpacing(10)
        self.blk_state = ui.label("", "muted")
        self.blk_state.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        bb.addWidget(self.blk_state, 1)
        self.blk_vals_btn = small_button(tr("Parameters…"), self.edit_block_values,
                                         tr("Set block parameter values or expressions"))
        self.blk_vals_btn.hide()
        bb.addWidget(self.blk_vals_btn)
        self.blk_detach_btn = small_button(tr("Detach"), self.toggle_detach,
                                           tr("Edit the block's registers here; the driver of the original IP may then not match"))
        bb.addWidget(self.blk_detach_btn)
        self._blk_bar = bar
        bpl.addWidget(bar)
        from axil_studio.tools import ip_widgets as PW
        self._PW = PW
        trow, self.blk_tiles = PW.tile_row([tr("Base"), tr("Size"), tr("Registers"), tr("Memories"), tr("Port prefix")],
                                           big=False)
        bpl.addLayout(trow)
        self.blk_map = QTableWidget(0, 5)
        self.blk_map.setHorizontalHeaderLabels([tr("Field"), tr("Offset"), tr("Type"), tr("Top-level port"), ""])
        self.blk_map.verticalHeader().setVisible(False)
        self.blk_map.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.blk_map.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.blk_map.setShowGrid(False)
        self.blk_map.verticalHeader().setDefaultSectionSize(30)
        bh = self.blk_map.horizontalHeader()
        for c in range(5):
            bh.setSectionResizeMode(c, QHeaderView.ResizeMode.Stretch if c == 3 else QHeaderView.ResizeMode.ResizeToContents)
        bpl.addWidget(self.blk_map, 1)

        self._reg_view = QWidget()
        rvl = QVBoxLayout(self._reg_view)
        rvl.setContentsMargins(0, 0, 0, 0)
        rvl.setSpacing(10)
        self.bitmap = BitMap()
        self.bitmap.fieldClicked.connect(self._select_field)
        self.bitmap.fieldActivated.connect(self._activate_field)
        self.bitmap.freeBitActivated.connect(self.add_field)
        self.bitmap.unplacedDropped.connect(self._drop_on_bitmap)
        self.bitmap.fieldMoved.connect(self._move_field)
        self.bitmap.widths_of = lambda idx: [self.spec.unplaced[i].width for i in idx if i < len(self.spec.unplaced)]
        rvl.addWidget(self.bitmap)

        self.fields = FieldsTree()
        self.fields.unplacedDropped.connect(lambda idx: self._place(idx, self._sel_reg()))
        self.fields.dragStarted.connect(self._list_drag_started)
        self.fields.setHeaderLabels([tr("Bit field"), tr("Bits"), tr("Type"), tr("Data type"), "Reset", tr("Value meanings"), "Port",
                                     tr("Description"), ""])
        self.fields.setAlternatingRowColors(True)
        self.fields.setUniformRowHeights(False)
        self.fields.setIndentation(18)
        self.fields.setExpandsOnDoubleClick(False)
        fh = self.fields.header()
        fh.setStretchLastSection(False)
        fh.setSectionResizeMode(C_DESC, QHeaderView.ResizeMode.Stretch)
        ui.actions_column(fh, C_ACT)
        self.fields.itemClicked.connect(self._item_clicked)
        self.fields.itemDoubleClicked.connect(self._item_double_clicked)
        self.fields.currentItemChanged.connect(lambda *_: self._field_selection_changed())
        self.fields.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.fields.customContextMenuRequested.connect(self._field_menu)
        rvl.addWidget(self.fields, 1)
        # every list bar: actions on the left, Sil on the far right
        fbar = QHBoxLayout()
        fbar.setSpacing(4)
        fbar.addStretch(1)
        self.legend = []
        for k in G.LEGEND_KINDS:
            dot = ui.label("", "muted")
            dot.setToolTip(f"{KIND_SHORT[k]}: {G.KIND_HELP[k]}")
            dot.setProperty("kind", k)
            fbar.addWidget(dot)
            fbar.addSpacing(6)
            self.legend.append(dot)
        rvl.addLayout(fbar)
        self._detail_stack = QStackedWidget()
        self._detail_stack.addWidget(self._reg_view)
        self._detail_stack.addWidget(self.block_bar)
        fl.addWidget(self._detail_stack, 1)
        unp_box = ui.Card(margins=14, spacing=8)
        ul = unp_box.lay
        uhead = QHBoxLayout()
        self.unp_title = ui.label(tr("UNPLACED BIT FIELDS"), "section")
        self.unp_title.setToolTip(tr("Bit fields not in any register yet (not part of the HDL).\nDrag onto the bit map or a register; dragging a placed field here takes it back."))
        uhead.addWidget(self.unp_title)
        uhead.addStretch(1)
        hint = ui.label(tr("drag: onto the bit map / a register"), "muted")
        hint.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        hint.setToolTip(self.unp_title.toolTip())
        uhead.addWidget(hint)
        ul.addLayout(uhead)
        self.unplaced = UnplacedTree()
        self.unplaced.deleteRequested.connect(self.delete_unplaced)
        self.unplaced.placedDropped.connect(self.unplace_field)
        self.unplaced.itemDoubleClicked.connect(lambda *_: self.place_selected())
        self.unplaced.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.unplaced.customContextMenuRequested.connect(self._unplaced_menu)
        ul.addWidget(self.unplaced, 1)
        ubar = QHBoxLayout()
        ubar.setSpacing(4)
        self.place_btn = small_button(tr("Place in bit field"), self.place_selected,
                                      tr("Put the selected ones on the free bits of the selected register (double-click works too)"))
        self.place_new_btn = small_button(tr("Place in new register"), lambda: self.place_selected(new_register=True),
                                          tr("Put the selected ones in new registers; more are added for those that do not fit"))
        ubar.addWidget(self.place_btn)
        ubar.addWidget(self.place_new_btn)
        ubar.addStretch(1)
        clr = small_button(tr("Delete all"), self.clear_unplaced)
        ubar.addWidget(clr)
        self._struct.append(clr)
        ul.addLayout(ubar)
        self.unplaced.itemSelectionChanged.connect(self._update_place_buttons)
        right = QSplitter(Qt.Orientation.Vertical)
        right.setChildrenCollapsible(False)
        right.addWidget(ftab)
        right.addWidget(unp_box)
        right.setSizes([520, 240])
        split.addWidget(right)
        split.setStretchFactor(1, 1)
        split.setSizes([420, 820])
        # the register page; an IP definition adds its steps around it (tools/ip_editor.py)
        regs_page = QWidget()
        rp = QVBoxLayout(regs_page)
        rp.setContentsMargins(0, 0, 0, 0)
        rp.setSpacing(8)
        rp.addWidget(self.lock_banner)
        self.param_bar = QFrame()
        self.param_bar.setObjectName("ParamBar")
        self.param_bar.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.param_bar.setFixedHeight(38)
        pbl = QHBoxLayout(self.param_bar)
        pbl.setContentsMargins(12, 4, 12, 4)
        pbl.setSpacing(10)
        pbl.addWidget(ui.label(tr("PREVIEW"), "section"))
        p_scroll = QScrollArea()
        p_scroll.setWidgetResizable(True)
        p_scroll.setFrameShape(QFrame.Shape.NoFrame)
        p_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        p_host = QWidget()
        self.param_form = QHBoxLayout(p_host)
        self.param_form.setContentsMargins(0, 0, 0, 0)
        self.param_form.setSpacing(10)
        p_scroll.setWidget(p_host)
        pbl.addWidget(p_scroll, 1)
        pbl.addWidget(small_button(tr("Defaults"), self._reset_param_bar, tr("Reset preview parameters to defaults")))
        self.param_bar.hide()
        self._param_edits = {}
        rp.addWidget(self.param_bar)
        rp.addWidget(split, 1)
        self.ip_steps = IpSteps(self, regs_page)
        self.body.addWidget(self.ip_steps, 1)

        # ---- validation strip
        self.issues = ui.IssueList()     # shown in the window's status bar

        self.name_ed.textEdited.connect(self._form_changed)
        self.version_ed.textEdited.connect(self._form_changed)
        self.panel_cb.currentTextChanged.connect(self._form_changed)
        QShortcut(QKeySequence("Ctrl+R"), self, self.add_reg)
        QShortcut(QKeySequence("Ctrl+K"), self, lambda: (self.search_ed.setFocus(), self.search_ed.selectAll()))
        QShortcut(QKeySequence("Ctrl+F"), self, lambda: self.add_field())
        for key in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            QShortcut(QKeySequence(key), self.reg_tree, self.del_reg, context=Qt.ShortcutContext.WidgetShortcut)
            QShortcut(QKeySequence(key), self.fields, self._delete_current,
                      context=Qt.ShortcutContext.WidgetShortcut)
        for key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            QShortcut(QKeySequence(key), self.reg_tree, self.edit_reg, context=Qt.ShortcutContext.WidgetShortcut)
            QShortcut(QKeySequence(key), self.fields, lambda: self._item_double_clicked(self.fields.currentItem()),
                      context=Qt.ShortcutContext.WidgetShortcut)
        self._paint_legend()
        self._start()

    # ================================================================ window menus
    def build_menus(self, menubar):
        m = menubar.addMenu("&Register Map")
        win = self.window()

        def act(text, slot, shortcut=None):
            a = QAction(text, win)
            a.triggered.connect(slot)
            if shortcut:
                a.setShortcut(QKeySequence(shortcut))
                a.setShortcutContext(Qt.ShortcutContext.WindowShortcut)
            m.addAction(a)
            return a
        act(tr("New IP…"), self.new_ip)
        act(tr("Open IP (IP Library)…"), self.choose_ip, "Ctrl+Shift+O")
        act(tr("Import (.regspec.json)…"), self.open_spec)
        m.addSeparator()
        act(tr("Save"), self.save, "Ctrl+Shift+S")
        act(tr("Save as (project / library / file)…"), lambda: self.save_as())
        m.addSeparator()
        act(tr("New register"), self.add_reg)
        act(tr("New bit field"), lambda: self.add_field())
        act(tr("Import block…"), self.import_block)
        m.addSeparator()
        act(tr("Export to Excel…"), self.export_xlsx)
        act(tr("Show HDL in the HDL Generator"), self.open_in_hdl_generator)

    # ================================================================ state
    def _start(self):
        ips = self.ctx.project.ips
        if ips:
            self._open_ip(ips[0].name)
        else:
            self._load_spec()

    def _snapshot(self):
        return {"spec": self.spec.to_dict(), "template": copy.deepcopy(self.template)}

    def _sync_template(self):
        """Write edited registers and unplaced fields back into `self.template` and rebuild the IP steps."""
        d = self.template
        if d is None:
            return
        cur = self.spec.to_dict()
        for k in ("module", "version", "desc", "ip_version", "panel"):
            if k in cur:
                d[k] = cur[k]
            else:
                d.pop(k, None)
        if cur.get("unplaced"):
            d["unplaced"] = cur["unplaced"]
        else:
            d.pop("unplaced", None)
        if not self._elab_failed and not T.has_register_formulas(d):
            if self._layout or W._has_mirror(d) or self._mirrors or any(
                    getattr(f, "mirror", None) for r in self.spec.registers for f in r.fields):
                self._split_registers(d)
                self._mirrors = {}
            else:
                d["registers"] = cur["registers"]
        self.ip_steps.rebuild()
        self._refresh_param_bar()

    def _mark(self):
        if self.template is not None:
            self._sync_template()
        self.history.push(self._snapshot())
        self.dirty = not self.history.is_saved()
        self._show_origin()
        self._validate()

    def _set_clean(self):
        self.dirty = False
        self.history.mark_saved()
        self._show_origin()

    # ------------------------------------------------------------ undo / redo (Edit menu)
    def history_target(self):
        return self

    def can_undo(self):
        return self.history.can_undo()

    def can_redo(self):
        return self.history.can_redo()

    def undo(self):
        return self._apply_snapshot(self.history.undo())

    def redo(self):
        return self._apply_snapshot(self.history.redo())

    def _apply_snapshot(self, state):
        if state is None:
            return False
        reg, fld = self._sel_reg(), self._selected_field_name()
        if isinstance(state, dict) and "spec" in state and "template" in state:
            self.spec = G.ModuleSpec.from_dict(state["spec"])
            self.template = copy.deepcopy(state["template"])
            self.ip_steps.template = self.template
            self.ip_steps.steps.setVisible(self.template is not None)
        else:
            self.spec = G.ModuleSpec.from_dict(state)
        self.dirty = not self.history.is_saved()
        self._show_spec_widgets()
        if self.template is not None:
            self.ip_steps.rebuild()
        names = {r.name for r in self.spec.registers}
        if reg and reg.name in names:
            self._refresh_regs(reg.name)
            if fld:
                self._select_field(fld)
        return True

    def _show_origin(self):
        """One pill: where "Kaydet" writes, with a dot (and the warning colour) while there are
        unsaved changes."""
        o = self.origin
        if o is None or o[0] == "other":
            text, state = (tr("no save location yet") if o is None else o[1]), ""
            tip = tr("Not saved anywhere yet: Save asks where")
        elif o[0] == "project":
            n = len(self.ctx.project.instances_of(o[1]))
            text, state = tr("in project: {0}").format(o[1]), "ok"
            tip = tr("Project IP definition · {0}× in the address map").format(n)
        elif o[0] == "file":
            text, state = tr("file: {0}").format(os.path.basename(o[1])), ""
            tip = tr("{0}\nSave writes to this file").format(o[1])
        else:
            text, state = tr("library: {0}").format(o[1]), "ok"
            tip = tr("Save writes it to the library {0} as version {1}").format(o[1], self.spec.version)
        if self.dirty:
            text, state, tip = f"● {text}", "warn", tip + tr("\nThere are unsaved changes")
        self.origin_pill.set(text, state)
        self.origin_pill.setToolTip(tip)

    def _load_spec(self):
        """Show a register map that was just opened (its undo history starts here)."""
        self.history.reset(self._snapshot(), saved=not self.dirty)
        self._show_spec_widgets()

    def _show_spec_widgets(self):
        self._loading = True
        self.search_ed.blockSignals(True)       # another register map: start without a filter
        self.search_ed.clear()
        self.search_ed.blockSignals(False)
        self.name_ed.setText(self.spec.module)
        self.version_ed.setText(self.spec.version)
        self._fill_panel_ids()
        self.panel_cb.setCurrentText(self.spec.panel or "")
        self._show_desc()
        self._loading = False
        self._update_lock()
        self._show_origin()
        self._refresh_param_bar()
        self._size_field_columns()
        self._refresh_regs()
        self._refresh_unplaced()
        self._validate()

    def _size_field_columns(self):
        """Size field-tree columns once per spec using bounded caps so switching registers never wiggles columns."""
        mono = QFontMetrics(theme.mono_font())
        ui_fm = QFontMetrics(self.fields.font())
        bold = QFontMetrics(self.fields.font())
        bounds = {
            C_NAME: (100, 170, bold),
            C_BITS: (68, 92, mono),
            C_KIND: (68, 105, bold),
            C_TYPE: (88, 130, ui_fm),
            C_RESET: (80, 112, mono),
            C_VALUES: (105, 140, ui_fm),
            C_PORT: (110, 190, mono),
        }
        hdr = self.fields.headerItem()
        widths = {}
        for c, (lo, hi, fm) in bounds.items():
            hdr_w = ui_fm.horizontalAdvance(hdr.text(c)) + 18 if hdr else lo
            widths[c] = max(lo, min(hi, hdr_w))
        for r in self.spec.registers:
            for f in r.fields:
                kind = f.kind + "".join(f" · {s}" for s, on in (("irq", f.irq), ("sync", f.sync)) if on)
                has_reset = f.kind in ("RW", "CONST") + G.STORED_KINDS
                reset = N.format_value(f.reset, f.width, f.fmt) if has_reset else ""
                ports = (", ".join(G.port_names(r, f)) if f.kind in G.KINDS else "") or "—"
                mref = self.mirror_of(r, f) if self.template is not None else None
                if mref:
                    ports = f"= {mref}"
                vals = (f.name, f.bits, kind, N.label(f.fmt, f.width), reset, "", ports)
                for c, txt in enumerate(vals):
                    if c in bounds:
                        lo, hi, fm = bounds[c]
                        widths[c] = max(widths[c], min(hi, fm.horizontalAdvance(txt) + 20))
        for c, w in widths.items():
            self.fields.setColumnWidth(c, w)

    def _refresh_param_bar(self):
        if self.template is None:
            self.param_bar.hide()
            return
        try:
            params = T.parameters(self.template)
        except G.SpecError:
            params = []
        if not params:
            self.param_bar.hide()
            return
        t = theme.manager().tokens
        self.param_bar.setStyleSheet(
            f"#ParamBar {{ background: {t['surface2']}; border: 1px solid {t['border']}; border-radius: 6px; }}")
        names = [p["name"] for p in params]
        if names != list(self._param_edits):
            while self.param_form.count():
                w_ = self.param_form.takeAt(0).widget()
                if w_ is not None:
                    w_.deleteLater()
            self._param_edits = {}
            for p in params:
                pname = p["name"]
                val = self.ip_steps.preview.get(pname, p.get("default", 0))
                if p.get("type") == "bool":
                    cb = QCheckBox(pname)
                    cb.setChecked(bool(val))
                    cb.setProperty("mono", "true")
                    cb.setToolTip(p.get("desc") or pname)
                    cb.toggled.connect(lambda on, n=pname: self._param_bar_edited(n, on))
                    self.param_form.addWidget(cb)
                    self._param_edits[pname] = cb
                else:
                    lb = QLabel(pname)
                    lb.setFont(theme.mono_font())
                    lb.setProperty("role", "muted")
                    self.param_form.addWidget(lb)
                    ed = QLineEdit(str(val))
                    ed.setFont(theme.mono_font())
                    ed.setProperty("mono", "true")
                    ed.setFixedWidth(68)
                    ed.setToolTip(f"{p.get('desc') or pname} ({p.get('min', 0)}..{p.get('max', 0)})")
                    ed.editingFinished.connect(lambda n=pname, e=ed: self._param_bar_edited(n, e.text().strip()))
                    self.param_form.addWidget(ed)
                    self._param_edits[pname] = ed
        else:
            for p in params:
                w_ = self._param_edits[p["name"]]
                val = self.ip_steps.preview.get(p["name"], p.get("default", 0))
                w_.blockSignals(True)
                if isinstance(w_, QCheckBox):
                    w_.setChecked(bool(val))
                else:
                    w_.setText(str(val))
                w_.blockSignals(False)
        self.param_bar.show()

    def _param_bar_edited(self, name, value):
        self.ip_steps.preview[name] = value
        self.registers_from_template()
        self.ip_steps.rebuild()

    def _reset_param_bar(self):
        if self.template is None:
            return
        try:
            self.ip_steps.preview = {p["name"]: p.get("default", 0) for p in T.parameters(self.template)}
        except G.SpecError:
            self.ip_steps.preview = {}
        self.registers_from_template()
        self.ip_steps.rebuild()

    def _fixed_ip(self):
        """The open project IP when it brings its own HDL (generator / fixed sources), else None."""
        from axil_studio.core.export import _has_slave
        if not (self.origin and self.origin[0] == "project"):
            return None
        ip = self.ctx.project.get_ip(self.origin[1])
        return ip if ip is not None and not _has_slave(ip) else None

    def _update_lock(self):
        """An IP whose HDL is ready-made keeps its register structure: only descriptions, data types
        and value meanings can be changed (they go into the documentation and the interfaces)."""
        ip = self._fixed_ip()
        if ip is None:
            self.fixed_hdl = ""
        elif ip.hdl_gen:
            self.fixed_hdl = tr("The HDL of {0} is made by the generator “{1}”").format(ip.name, ip.hdl_gen)
        else:
            self.fixed_hdl = tr("{0} brings its own HDL files").format(ip.name)
        locked = bool(self.fixed_hdl)
        self.lock_banner.setText(tr("{0}: the register structure is locked. Descriptions, data types and value "
                                    "meanings can still be edited.").format(self.fixed_hdl))
        self.lock_banner.setVisible(locked)
        for w in self._struct:
            w.setEnabled(not locked)
        self.name_ed.setReadOnly(locked)
        self.version_ed.setReadOnly(locked)
        self._update_place_buttons()

    def _locked(self, *regs):
        """True (with a status message) when the register structure may not change (also when one of
        `regs` belongs to an imported block)."""
        if self.fixed_hdl:
            self.status(tr("{0}: the register structure cannot be changed").format(self.fixed_hdl))
            return True
        for r in regs:
            b = self._block_of(r) if r is not None else None
            if b is not None and not b["detached"]:
                self.status(tr("{0} belongs to the imported block {1}: Detach it to edit").format(r.name, b["name"]))
                return True
        return False

    # ------------------------------------------------------------ blocks of a composite IP
    def _block_of(self, r):
        """The layout entry of the block register `r` lies in (None: this IP's own registers)."""
        return next((b for b in self._layout if b["base"] <= r.offset < b["base"] + b["size"]), None)

    def _block_entry(self, name):
        return next((b for b in (self.template or {}).get("blocks", []) or [] if b.get("name") == name), None)

    def _sel_block(self):
        """Name of the block whose row is selected ("" for this IP's own registers), else None."""
        it = self.reg_tree.currentItem()
        key = it.data(0, ROLE) if it else None
        return key[2:] if isinstance(key, str) and key.startswith("b:") else None

    def _split_registers(self, d):
        """Write the edited composite map back into definition `d`: this IP's registers to "registers"
        (with their mirrors), a detached block's registers to its entry (unprefixed, offsets in the block)."""
        old = {(r.get("name"), f.get("name")): f["mirror"] for r in d.get("registers", []) or []
               for f in r.get("fields", []) or [] if f.get("mirror")}
        old.update(self._mirrors)
        old.update({(r.name, f.name): f.mirror for r in self.spec.registers for f in r.fields
                    if getattr(f, "mirror", None)})
        local, per = [], {}
        for r in self.spec.to_dict()["registers"]:
            off = int(str(r["offset"]), 0)
            b = next((x for x in self._layout if x["base"] <= off < x["base"] + x["size"]), None)
            if b is None:
                for f in r.get("fields", []):
                    if (r["name"], f["name"]) in old:
                        f["mirror"] = old[(r["name"], f["name"])]
                local.append(r)
            else:
                per.setdefault(b["name"], []).append(r)
        for b in self._layout:
            e = next((x for x in d.get("blocks", []) or [] if x.get("name") == b["name"]), None)
            if e is not None and e.get("detached"):
                pre = b["name"].upper() + "_"
                e["registers"] = [dict(r, name=r["name"][len(pre):] if r["name"].startswith(pre) else r["name"],
                                       offset=f"0x{int(str(r['offset']), 0) - b['base']:02X}")
                                  for r in per.get(b["name"], [])]
        d["registers"] = local

    def _ensure_template(self):
        """Blocks live in an IP definition: a plain register map becomes one (with no core)."""
        if self.template is None:
            d = self.spec.to_dict()
            d["generate"] = "regs"
            self.template = d
            base = os.path.dirname(self.origin[1]) if self.origin and self.origin[0] == "file" else (self.outdir or ROOT)
            self.ip_steps.set_template(d, base)
        return self.template

    def import_block(self):
        if self._locked():
            return
        start = self.ip_steps.base_dir or self.outdir or ROOT
        taken = {b.get("name", "") for b in (self.template or {}).get("blocks", []) or []}
        res = AddBlockDialog.ask_block(self, self.ctx.libraries, start, SPEC_FILTER, taken)
        if not res:
            return
        kind, src_or_lib, entry, name, base, embed, values = res
        if kind == "library":
            self.add_block_from_library(src_or_lib, entry, name=name, base=base, embed=embed, values=values)
        else:
            self.add_block(src_or_lib, name=name, base=base, values=values)

    def add_block_from_library(self, lib, entry, name=None, base="", embed=False, values=None):
        """Add `entry` from `lib` as a composite block (library-linked or embedded snapshot)."""
        had = self.template is not None
        d = self._ensure_template()
        if had and not T.has_register_formulas(d):
            self._split_registers(d)
        raw_name = name or re.sub(r"\W", "_", entry.name.lower()) or "blk"
        taken = {b.get("name") for b in d.get("blocks", []) or []}
        n, k = raw_name, 2
        while n in taken:
            n, k = f"{raw_name}{k}", k + 1
        base_dir = self.ip_steps.base_dir or ROOT
        bentry = W.block_from_entry(n, lib, entry, base_dir=base_dir, base=base or "",
                                    values=values, embed=embed)
        d.setdefault("blocks", []).append(bentry)
        if not d.get("core") and not d.get("cores"):
            d["generate"] = "regs"
        self.registers_from_template(select="b:" + n)
        self.template_changed()
        lbl = tr("embedded") if embed else f"{lib.name} · {entry.name}"
        self.status(tr("Block {0} imported from {1}").format(n, lbl))
        return n

    def add_block(self, path, name=None, base="", values=None):
        """Add the register map at `path` as a block (name: from its module, without _regs)."""
        try:
            with open(path, encoding="utf-8") as fh:
                bd = json.load(fh)
        except (OSError, ValueError) as exc:
            return self.error(tr("Could not open"), exc)
        had = self.template is not None
        d = self._ensure_template()
        if had and not T.has_register_formulas(d):
            self._split_registers(d)
        name = name or re.sub(r"_regs$", "", str(bd.get("module") or os.path.basename(path).split(".")[0])).lower()
        name = re.sub(r"\W", "_", name) or "blk"
        taken = {b.get("name") for b in d.get("blocks", []) or []}
        n, k = name, 2
        while n in taken:
            n, k = f"{name}{k}", k + 1
        base_dir = self.ip_steps.base_dir or os.path.dirname(path)
        try:
            rel = os.path.relpath(path, base_dir).replace(os.sep, "/")
        except ValueError:
            rel = path.replace(os.sep, "/")
        bentry = {"name": n, "src": rel}
        if base:
            bentry["base"] = base
        if values:
            bentry["values"] = dict(values)
        d.setdefault("blocks", []).append(bentry)
        if not d.get("core") and not d.get("cores"):
            d["generate"] = "regs"
        self.registers_from_template(select="b:" + n)
        self.template_changed()
        self.status(tr("Block {0} imported from {1}").format(n, rel))
        return n

    def _block_change(self, name):
        self.registers_from_template(select="b:" + name if name is not None else None)
        self.template_changed()

    def edit_block_base(self):
        name = self._sel_block()
        e = self._block_entry(name) if name else None
        if e is None:
            return
        b = next(x for x in self._layout if x["name"] == name)
        text, ok = QInputDialog.getText(self, tr("Base offset"),
                                        tr("Base offset of {0} (size 0x{1:X}); empty: Auto").format(name, b["size"]),
                                        text=str(e.get("base", "")))
        if ok:
            self.set_block_base(name, text)

    def set_block_base(self, name, text):
        e = self._block_entry(name)
        b = next((x for x in self._layout if x["name"] == name), None)
        if e is None or b is None:
            return False
        text = str(text).strip()
        v = None
        if text and text.lower() != "auto":
            try:
                v = int(text, 0)
            except ValueError:
                self.status(tr("Not a number: {0}").format(text))
                return False
            if v % b["size"]:
                self.status(tr("The base must be a multiple of the block size 0x{0:X}").format(b["size"]))
                return False
        self._split_registers(self.template)
        if v is None:
            e.pop("base", None)
        else:
            e["base"] = f"0x{v:04X}"
        self._block_change(name)
        return True

    def toggle_detach(self, ask=True):
        name = self._sel_block()
        e = self._block_entry(name) if name else None
        if e is None:
            return
        b = next(x for x in self._layout if x["name"] == name)
        if not e.get("detached"):
            if b.get("template"):
                return self.status(tr("{0} is a register map template with parameters: it cannot be detached").format(name))
            if ask and not ui.confirm(self, tr("Detach block"), tr(
                    "The registers of {0} become editable here. The driver of the original IP may then not match "
                    "this IP.").format(name), ok=tr("Detach")):
                return
            self._split_registers(self.template)
            _p, bd = W.load_block(e, self.ip_steps.base_dir, libraries=self.ctx.libraries)
            e["detached"] = True
            e["registers"] = bd.get("registers", [])
        else:
            if not e.get("src") and not (e.get("library") and e.get("ip")):
                return self.status(tr("{0} is embedded with no external library or file link").format(name))
            if ask and not ui.confirm(self, tr("Attach block"), tr(
                    "The edits made to {0} here are dropped; its registers come from its source again.").format(name),
                    ok=tr("Attach")):
                return
            self._split_registers(self.template)
            e.pop("detached", None)
            e.pop("registers", None)
        self._block_change(name)

    def edit_block_values(self):
        name = self._sel_block()
        e = self._block_entry(name) if name else None
        if e is None:
            return
        try:
            _p, bd = W.load_block(e, self.ip_steps.base_dir, libraries=self.ctx.libraries)
            params = T.parameters(bd)
        except G.SpecError:
            params = []
        if not params:
            return self.status(tr("Block {0} has no parameters").format(name))
        res = BlockValuesDialog.ask(self, tr("Block parameters: {0}").format(name), params, e.get("values"))
        if res is None:
            return
        if res:
            e["values"] = res
        else:
            e.pop("values", None)
        self._block_change(name)

    def remove_block(self, ask=True):
        name = self._sel_block()
        d = self.template
        if not name or d is None:
            return
        if ask and not ui.confirm(self, tr("Remove block"), tr("Block {0} and its registers are removed from this IP.")
                                  .format(name)):
            return
        self._split_registers(d)
        prefix = name.lower() + "."
        for r in d.get("registers", []) or []:
            for f in r.get("fields", []) or []:
                if str(f.get("mirror", "")).lower().startswith(prefix):
                    f.pop("mirror", None)
        self._mirrors = {k: v for k, v in self._mirrors.items() if not str(v).lower().startswith(prefix)}
        if d.get("unplaced"):
            kept_u = [u for u in d["unplaced"] if not str(u.get("mirror", "")).lower().startswith(prefix)]
            if kept_u:
                d["unplaced"] = kept_u
            else:
                d.pop("unplaced", None)
        self.spec.unplaced = [u for u in self.spec.unplaced if not str(u.mirror).lower().startswith(prefix)]
        d["blocks"] = [b for b in d.get("blocks", []) if b.get("name") != name]
        if not d["blocks"]:
            d.pop("blocks")
        self._block_change(None)

    def mirror_field(self, target=None):
        """Put a read-only copy of the selected field of an imported block into a register of this IP
        (target: its name, "" for a new register, None: ask)."""
        r, f = self._sel_field()
        b = self._block_of(r) if r is not None else None
        if f is None or b is None:
            return
        own = [x for x in self.spec.regs if self._block_of(x) is None]
        if target is None:
            names = [x.name for x in own] + [tr("+ new register")]
            pick, ok = QInputDialog.getItem(self, tr("Mirror"), tr("Read-only copy of {0}.{1} in register:")
                                            .format(r.name, f.name), names, 0, False)
            if not ok:
                return
            target = "" if pick == names[-1] else pick
        ref = f"{b['name']}.{r.name[len(b['name']) + 1:]}.{f.name}"
        if not target:
            end = max([x.offset + 4 * x.slots for x in own] + [0])
            if end + 4 > min(x["base"] for x in self._layout):
                return self.status(tr("No room for a new register below the first block"))
            n, k = f"{b['name'].upper()}_COPY", 2
            while n in {x.name for x in self.spec.registers}:
                n, k = f"{b['name'].upper()}_COPY{k}", k + 1
            dst = G.RegSpec(n, end)
            dst.fields = []
            self.spec.registers.append(dst)
        else:
            dst = next((x for x in own if x.name == target), None)
            if dst is None:
                return
        used = 0
        for x in dst.fields:
            used |= x.mask
        lsb = next((k for k in range(33 - f.width) if not used & (((1 << f.width) - 1) << k)), None)
        if lsb is None:
            return self.status(tr("No room for {0} bits in {1}").format(f.width, dst.name))
        fname = f.name if f.name not in {x.name for x in dst.fields} else f"{r.name}_{f.name}"
        new = G.FieldSpec(fname, lsb, f.width, "RO", 0, tr("Copy of {0}").format(ref), mirror=ref)
        dst.fields.append(new)
        self._mirrors[(dst.name, fname)] = ref
        self._refresh_regs(dst.name)
        self._refresh_fields(fname)
        self._mark()
        self.status(tr("{0}.{1}: read-only copy of {2}").format(dst.name, fname, ref))

    def _show_block_panel(self, name):
        """The prototype's block view in place of the bit map and the field list."""
        on = name is not None
        self._detail_stack.setCurrentIndex(1 if on else 0)
        self.add_field_btn.setVisible(not on)
        self.reload_btn.setVisible(False)
        if not on:
            return
        t = theme.manager().tokens
        self._blk_bar.setStyleSheet(f"#BlockBar {{ background: {t['row_alt']}; border: 1px solid {t['border']}; "
                                    f"border-radius: 6px; }}")
        b = next((x for x in self._layout if x["name"] == name), None)
        local = b is None
        if local:
            first = min((x["base"] for x in self._layout), default=self.spec.span)
            regs = [r for r in self.spec.regs if self._block_of(r) is None]
            b = {"name": tr("local"), "base": 0, "size": first, "detached": True, "src": "", "regs": [r.name for r in regs]}
        e = {} if local else (self._block_entry(name) or {})
        imp = not local and not b["detached"]
        src_lbl = IE.block_source_label(b) if not local else tr("Local registers")
        has_link = bool(e.get("src") or (e.get("library") and e.get("ip")))
        self.reg_title.setText(f"{b['name']}   ·   0x{b['base']:04X}   ·   block")
        self.reg_title.setToolTip(self.reg_title.text())
        sub_txt = "  ·  ".join(x for x in (
            src_lbl, b.get("entity") or "", f"0x{b['base']:04X} – 0x{b['base'] + b['size'] - 1:04X}") if x)
        self.reg_sub.setText(sub_txt)
        self.reg_sub.setToolTip(sub_txt)
        self.reload_btn.setVisible(imp and has_link)
        self._blk_bar.setVisible(not local)
        self.blk_base_ed.setText(f"0x{b['base']:04X}")
        fixed = bool(e.get("base"))
        self.blk_auto_btn.setStyleSheet(
            f"QToolButton {{ border: 1px solid {t['border'] if fixed else t['busy_b']}; border-radius: 6px; "
            f"padding: 2px 8px; font-size: 11px; background: {t['surface'] if fixed else t['busy_bg']}; "
            f"color: {t['muted'] if fixed else t['busy_t']}; }}")
        state_txt = (tr("linked to {0}").format(src_lbl) if imp
                     else tr("detached from {0} · editable").format(src_lbl))
        self.blk_state.setText(state_txt)
        self.blk_state.setToolTip(state_txt)
        self.blk_state.setStyleSheet(self._PW.mono_css(11) + f" color: {t['muted']};")
        self.blk_vals_btn.setVisible(not local and bool(b.get("template") or e.get("values")))
        self.blk_detach_btn.setText(tr("Attach") if b["detached"] else tr("Detach"))
        self.blk_detach_btn.setEnabled(not b.get("template") and (not b["detached"] or has_link))
        vals = (f"0x{b['base']:04X}", f"0x{b['size']:04X}", len(b["regs"]), 0, "—" if local else f"{b['name']}_")
        for k, v in zip(self.blk_tiles, vals):
            self.blk_tiles[k].set(v)
        self.blk_map.setVisible(not local)
        self.blk_map.setRowCount(0)
        if local:
            return
        inst = self.ip_steps.inst
        peer = {}
        for src, dst in (inst.nets if inst is not None else []):
            for a, c in ((src, dst), (dst, src)):
                if a[0] and a[0].startswith("regs.") and c[0] and c[0].startswith("core."):
                    peer.setdefault(a[0][5:], []).append(c[0][5:])
        mono = theme.mono_font()
        pre = b["name"].upper() + "_"
        for r in self.spec.regs:
            if self._block_of(r) is not b:
                continue
            for f in sorted(r.fields, key=lambda x: x.lsb):
                k = self.blk_map.rowCount()
                self.blk_map.insertRow(k)
                rname = r.name[len(pre):] if r.name.startswith(pre) else r.name
                ref = f"{b['name']}.{rname}.{f.name}"
                cells = [rname + ("" if f.name == "VAL" else "." + f.name), f"+0x{r.offset - b['base']:02X}", f.kind,
                         ", ".join(x.replace(".", ".", 1) for p in G.port_names(r, f) for x in peer.get(p, []))
                         or tr("no matching port")]
                for c, text in enumerate(cells):
                    it = QTableWidgetItem(text)
                    it.setFont(mono)
                    if c == 2:
                        it.setForeground(QColor(theme.kind_color(f.kind)))
                    if c == 3 and text == tr("no matching port"):
                        it.setForeground(QColor(t["danger"]))
                    self.blk_map.setItem(k, c, it)
                done = self._is_mirrored(ref)
                btn = QToolButton()
                btn.setText(tr("Mirrored") if done else tr("Mirror"))
                btn.setEnabled(not done and f.kind in G.KINDS)
                btn.setCursor(Qt.CursorShape.PointingHandCursor)
                btn.setStyleSheet(
                    f"QToolButton {{ border: 1px solid {t['busy_b']}; background: {t['busy_bg']}; color: {t['busy_t']}; "
                    f"border-radius: 6px; padding: 2px 8px; font-size: 11px; }} QToolButton:disabled {{ "
                    f"border-color: {t['border']}; background: {t['surface']}; color: {t['faint']}; }}")
                btn.clicked.connect(lambda _c=False, r=r, f=f, ref=ref: self.mirror_to_unplaced(r, f, ref))
                cell = QWidget()
                cl = QHBoxLayout(cell)
                cl.setContentsMargins(4, 2, 8, 2)
                cl.addStretch(1)
                cl.addWidget(btn)
                self.blk_map.setCellWidget(k, 4, cell)

    def _is_mirrored(self, ref):
        if any(getattr(f, "mirror", None) == ref for f in self.spec.unplaced):
            return True
        return any(self.mirror_of(r, f) == ref for r in self.spec.regs if self._block_of(r) is None for f in r.fields)

    def mirror_to_unplaced(self, r, f, ref=None):
        """Mirror (prototype): a read-only copy of a block field goes to the unplaced fields; placed in a
        register of this IP it reads the block's value."""
        b = self._block_of(r)
        if b is None:
            return
        if ref is None:
            ref = f"{b['name']}.{r.name[len(b['name']) + 1:]}.{f.name}"
        if self._is_mirrored(ref):
            return
        new = G.FieldSpec((r.name + ("" if f.name == "VAL" else "_" + f.name)).upper(), 0, f.width, "RO", 0,
                          tr("Copy of {0}").format(ref))
        new.mirror = ref
        self.spec.unplaced.append(new)
        self._refresh_unplaced(select=(len(self.spec.unplaced) - 1,))
        self._mark()
        self._show_block_panel(b["name"])
        self.status(tr("{0}: read-only copy of {1} in the unplaced bit fields").format(new.name, ref))

    def mirror_of(self, r, f):
        if getattr(f, "mirror", None):
            return f.mirror
        m = self._mirrors.get((r.name, f.name))
        if m:
            return m
        for x in (self.template or {}).get("registers", []) or []:
            if x.get("name") == r.name:
                return next((y.get("mirror") for y in x.get("fields", []) if y.get("name") == f.name and y.get("mirror")),
                            None)
        return None

    def _fill_panel_ids(self):
        """The interface ids found on this computer (the field stays free text)."""
        from axil_studio.i18n import language
        from axil_studio.interfaces.host import discover
        cur = self.panel_cb.currentText()
        self.panel_cb.blockSignals(True)
        self.panel_cb.clear()
        self.panel_cb.addItem("")
        for it in sorted(discover(self.ctx)[0].values(), key=lambda x: x.id):
            self.panel_cb.addItem(it.id)
            self.panel_cb.setItemData(self.panel_cb.count() - 1, f"{it.label(language())} · {it.folder}",
                                      Qt.ItemDataRole.ToolTipRole)
        self.panel_cb.setCurrentText(cur)
        self.panel_cb.blockSignals(False)

    def _form_changed(self, *_):
        if self._loading:
            return
        self.spec.module = self.name_ed.text().strip()
        self.spec.version = self.version_ed.text().strip()
        self.spec.panel = self.panel_cb.currentText().strip()
        self._refresh_fields(self._selected_field_name())
        self._mark()

    def _show_desc(self):
        first = single_line(self.spec.desc)
        self.desc_lbl.setText(first or "—")
        self.desc_lbl.setToolTip(self.spec.desc or tr("No description"))

    def edit_desc(self):
        """IP description in its own window: the first line goes into the HDL / C headers."""
        d = QDialog(self)
        d.setWindowTitle(tr("IP description: {0}").format(self.spec.module))
        d.resize(620, 420)
        lay = QVBoxLayout(d)
        lay.addWidget(ui.label(tr("The first line is the header description in the generated HDL and C files."),
                               "muted", wrap=True))
        ed = QPlainTextEdit(self.spec.desc)
        ed.setPlaceholderText(tr("What the IP does, the order of use, things to watch out for…"))
        lay.addWidget(ed, 1)
        box = QDialogButtonBox()
        box.addButton(tr("OK"), QDialogButtonBox.ButtonRole.AcceptRole)
        box.addButton(tr("Cancel"), QDialogButtonBox.ButtonRole.RejectRole)
        box.accepted.connect(d.accept)
        box.rejected.connect(d.reject)
        lay.addWidget(box)
        ed.setFocus()
        if d.exec() == QDialog.DialogCode.Accepted:
            text = ed.toPlainText().strip()
            if text != self.spec.desc:
                self.spec.desc = text
                self._show_desc()
                self._mark()

    def _validate(self):
        errs = self.spec.validate()
        if not errs:
            n = sum(len(r.fields) for r in self.spec.registers)
            self.issues.ok_text = (tr("No errors · {0} registers, {1} bit fields · address bits [{2}:2] · the IP uses 0x{3:X} bytes").format(len(self.spec.registers), n, self.spec.reg_aw + 1, self.spec.span)
                                   + (tr(" · has an interrupt output (o_irq)") if self.spec.has_irq() else ""))
            n_unp = len(self.spec.unplaced)
            if n_unp:
                self.issues.ok_text += tr(" · {0} unplaced bit fields (not part of the HDL)").format(n_unp)
        self.issues.set_issues(errs)
        self._refresh_spec_window()
        return errs

    # ================================================================ spec view
    def spec_data(self):
        """The HDL spec of the register map being edited (core/hdlspec.py)."""
        return H.ip_hdlspec(self.spec)

    def show_spec(self):
        if self._spec_win is None:
            w = self._spec_win = QWidget(self, Qt.WindowType.Window)
            w.setWindowTitle(f"{self.title}: Spec")
            lay = QVBoxLayout(w)
            lay.setContentsMargins(0, 0, 0, 0)
            w.view = ui.SpecView(tr("HDL spec (read-only): the data that goes from this register map to the VHDL, only what changes the code (registers, bit fields, their types, strobes, reset values). Follows the edits."))
            lay.addWidget(w.view)
            w.resize(640, 720)
        self._spec_win.show()
        self._spec_win.raise_()
        self._spec_win.activateWindow()
        self._refresh_spec_window()

    def _refresh_spec_window(self):
        w = self._spec_win
        if w is not None and w.isVisible():
            w.view.set_data(self.spec_data())

    def _name_taken(self, names, name, old=None):
        if name != old and name in names:
            QMessageBox.warning(self, self.title, tr("The name “{0}” is already used in this register.").format(name))
            return True
        return False

    # ================================================================ registers
    def _sel_reg(self):
        it = self.reg_tree.currentItem()
        name = it.data(0, ROLE) if it else None
        return next((r for r in self.spec.registers if r.name == name), None)

    def _search(self):
        return self.search_ed.text().strip().lower() if hasattr(self, "search_ed") else ""

    def _field_hit(self, f, q):
        return bool(q) and (q in f.name.lower() or q in f.desc.lower())

    def _refresh_regs(self, select=None):
        cur = self._sel_reg()
        keep = select or (cur.name if cur else None)
        mono = theme.mono_font()
        q = self._search()
        accent = theme.manager().color("accent")
        self.reg_tree.blockSignals(True)
        self.reg_tree.clear()
        target = None
        span = max([self.spec.span] + [b["base"] + b["size"] for b in self._layout])
        digits = max(2, (max(span - 1, 1).bit_length() + 3) // 4) if self._layout else 2
        muted = QColor(theme.manager().tokens["muted"])
        if self._layout:
            groups = [(None, [r for r in self.spec.regs if self._block_of(r) is None])]
            groups += [(b, [r for r in self.spec.regs if self._block_of(r) is b]) for b in self._layout]
            groups.sort(key=lambda g: g[0]["base"] if g[0] else 0)
        else:
            groups = [(None, self.spec.regs)]
        for b, regs in groups:
            if self._layout:
                state = tr("imported") if b and not b["detached"] else tr("detached") if b else tr("local")
                size = b["size"] if b else min(x["base"] for x in self._layout)
                tag = f"{size // 1024} KB" if size >= 1024 else f"{size} B"
                key = "b:" + (b["name"] if b else "")
                hdr = QTreeWidgetItem(["", f"0x{(b['base'] if b else 0):0{digits}X}", "", ""])
                hdr.setData(0, ROLE, key)
                hdr.setFont(1, mono)
                hdr.setToolTip(0, b["src"] if b else tr("Registers defined in this IP"))
                band = QColor(theme.manager().tokens["surface2"])
                for c in range(5):
                    hdr.setBackground(c, band)
                self.reg_tree.addTopLevelItem(hdr)
                lab = QLabel(f"<b>{'▣' if b and not b['detached'] else '▢'} {b['name'] if b else tr('local')}</b>"
                             f"&nbsp;&nbsp;<span style=\"font-family:'{mono.family()}'; font-size:10px; "
                             f"color:{theme.manager().tokens['faint']}\">{state} · {tag}</span>")
                lab.setStyleSheet("background: transparent; padding-left: 4px;")
                lab.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
                self.reg_tree.setItemWidget(hdr, 0, lab)
                if b is not None:
                    ui.tree_row_actions(self.reg_tree, hdr, 4, lambda: self.blk_base_ed.setFocus(), lambda: self.remove_block(),
                                        edit_tip=tr("Base offset"), delete_tip=tr("Remove block"))
                if keep == key:
                    target = hdr
            target = self._add_reg_rows(regs, q, mono, accent, digits, b, muted, keep) or target
        regs = [it for it in real_items(self.reg_tree) if not str(it.data(0, ROLE) or "").startswith("b:")]
        if target is None and regs:
            target = regs[0]
        add_tail_space(self.reg_tree)
        self.reg_tree.setCurrentItem(target)
        self.reg_tree.blockSignals(False)
        self._reg_changed()

    def _add_reg_rows(self, regs, q, mono, accent, digits, blk, muted, keep):
        """Rows of `regs` (of block `blk`, None: this IP's own); returns the row named `keep`."""
        locked = blk is not None and not blk["detached"]
        target = None
        for r in regs:
            hits = [f.name for f in sorted(r.fields, key=lambda f: -f.lsb) if self._field_hit(f, q)]
            if q and not hits and q not in r.name.lower() and q not in r.desc.lower():
                continue                       # filtered out by the search
            strobe = "/".join(s for s, on in (("wr", r.wr_strobe), ("rd", r.rd_strobe)) if on)
            label = ("     " if self._layout else "") + r.name + (f"   · {', '.join(hits)}" if hits else "")
            it = QTreeWidgetItem([label, f"0x{r.offset:0{digits}X}", r.access, strobe])
            it.setData(0, ROLE, r.name)
            it.setFont(1, mono)
            it.setToolTip(0, single_line(r.desc) + (tr("\nBit fields matching the search: {0}").format(', '.join(hits)) if hits else ""))
            if hits:
                it.setForeground(0, accent)
            elif locked:
                it.setForeground(0, QColor("#3A4250") if not theme.manager().dark else muted)
            kinds = [f.kind for f in sorted(r.fields, key=lambda x: x.lsb)]
            if kinds:
                it.setForeground(2, QColor(theme.kind_color(kinds[0])))
            it.setFont(2, mono)
            self.reg_tree.addTopLevelItem(it)
            if not locked:
                ui.tree_row_actions(self.reg_tree, it, 4, self.edit_reg, self.del_reg,
                                    edit_tip=tr("Edit register"), delete_tip=tr("Delete register"))
            if r.name == keep:
                target = it
        return target

    def _reg_changed(self):
        """Another register: show its fields; while searching, select the first field found."""
        self._refresh_fields()
        if hasattr(self, "place_btn"):
            self._update_place_buttons()
        r, q = self._sel_reg(), self._search()
        if r and q and not self._selected_field_name():
            hit = next((f.name for f in sorted(r.fields, key=lambda f: -f.lsb) if self._field_hit(f, q)), None)
            if hit:
                self._select_field(hit)

    def _is_reg_locked(self, r):
        if self.fixed_hdl:
            return True
        b = self._block_of(r) if r is not None else None
        return b is not None and not b["detached"]

    def _next_local_offset(self):
        """Next word-aligned offset for a new local register (staying below any imported block)."""
        own = [r for r in self.spec.regs if self._block_of(r) is None]
        off = max((r.offset + 4 * r.slots for r in own), default=0)
        if self._layout and off + 4 > min(b["base"] for b in self._layout):
            self.status(tr("No room for a new register below the first block"))
            return None
        return off

    @staticmethod
    def _reg_port_names(r):
        """All register-block port names belonging to register `r`."""
        ports = []
        for f in r.fields:
            if f.kind in G.KINDS:
                ports.extend(G.port_names(r, f))
        rn = r.name.lower()
        if r.wr_strobe:
            ports.append(f"o_{rn}_wr")
        if r.rd_strobe:
            ports.append(f"o_{rn}_rd")
        return ports

    def _reg_menu(self, pos):
        m = QMenu(self)
        free = not self.fixed_hdl
        if self._sel_block():
            m.addAction(tr("Base offset…"), self.edit_block_base)
            m.addAction(self.blk_detach_btn.text(), self.toggle_detach)
            m.addSeparator()
            m.addAction(tr("Remove block"), self.remove_block)
            m.exec(self.reg_tree.viewport().mapToGlobal(pos))
            return
        m.addAction(tr("New register"), self.add_reg).setEnabled(free)
        r = self._sel_reg()
        if r:
            rfree = not self._is_reg_locked(r)
            m.addAction(tr("Edit"), self.edit_reg).setEnabled(rfree or bool(self.fixed_hdl))
            m.addAction(tr("Duplicate"), self.dup_reg).setEnabled(rfree)
            m.addAction(tr("New bit field"), lambda: self.add_field()).setEnabled(rfree)
            m.addSeparator()
            m.addAction(tr("Delete"), self.del_reg).setEnabled(rfree)
        m.exec(self.reg_tree.viewport().mapToGlobal(pos))

    def _has_params(self):
        return bool(self.template is not None and (T.parameters(self.template) or T.has_register_formulas(self.template)))

    def _preview_env(self):
        if self.template is None:
            return {}
        try:
            names, _ = W.resolve(self.template, self.ip_steps.preview)
            return names
        except G.SpecError:
            return {}

    def _raw_reg_index(self, r):
        """Find index of elaborated `RegSpec` `r` in `self.template['registers']`, or None."""
        if not self.template or r is None:
            return None
        regs = self.template.get("registers") or []
        for idx, raw in enumerate(regs):
            if str(raw.get("name", "")) == r.name:
                return idx
        env = self._preview_env()
        for idx, raw in enumerate(regs):
            cnt = raw.get("count", 1)
            try:
                n = T.evaluate(cnt, env) if cnt != 1 else 1
            except G.SpecError:
                n = 1
            base_name = str(raw.get("name", ""))
            for i in range(max(1, n)):
                if T.substitute(base_name, env, i) == r.name:
                    return idx
        return None

    def add_reg(self):
        if self._locked():
            return
        off = self._next_local_offset()
        if off is None:
            return
        if self._has_params():
            env = self._preview_env()
            raw = RegDialog.ask_template(self, G.RegSpec(f"REG{off // 4}", off), tr("New register"), env=env)
            if not raw:
                return
            rname = raw.get("name", f"REG{off // 4}")
            nf = FieldDialog.ask_template(self, G.FieldSpec(rname, 0, 32), tr("{0}: new bit field").format(rname), env=env)
            if not nf:
                return
            raw["fields"] = [nf]
            self.template.setdefault("registers", []).append(raw)
            self.registers_from_template(select=rname)
            self.template_changed()
            return
        new = RegDialog.ask(self, G.RegSpec(f"REG{off // 4}", off), tr("New register"))
        if not new or self._name_taken({r.name for r in self.spec.registers}, new.name):
            return
        new.fields = []
        self.spec.registers.append(new)
        self._refresh_regs(new.name)
        self._mark()
        self.add_field()

    def edit_reg(self):
        r = self._sel_reg()
        if self._sel_block():
            return self.edit_block_base()
        if self._locked(r):
            return
        if not r:
            return
        if self._has_params():
            idx = self._raw_reg_index(r)
            if idx is not None:
                raw = self.template["registers"][idx]
                updated = RegDialog.ask_template(self, r, f"Register: {r.name}", tpl_reg=raw, env=self._preview_env())
                if not updated:
                    return
                updated["fields"] = raw.get("fields", [])
                self.template["registers"][idx] = updated
                self.registers_from_template()
                self.template_changed()
                return
        new = RegDialog.ask(self, r, f"Register: {r.name}", doc_only=bool(self.fixed_hdl))
        if not new or self._name_taken({x.name for x in self.spec.registers}, new.name, r.name):
            return
        if self.template is not None:
            ren = {}
            drop = []
            if new.name != r.name:
                for f in r.fields:
                    if f.kind in G.KINDS:
                        for old_p, new_p in zip(G.port_names(r, f), G.port_names(new, f)):
                            if old_p != new_p:
                                ren[old_p] = new_p
                if r.wr_strobe and new.wr_strobe:
                    ren[f"o_{r.name.lower()}_wr"] = f"o_{new.name.lower()}_wr"
                if r.rd_strobe and new.rd_strobe:
                    ren[f"o_{r.name.lower()}_rd"] = f"o_{new.name.lower()}_rd"
                for (rn, fn), ref in list(self._mirrors.items()):
                    if rn == r.name:
                        self._mirrors[(new.name, fn)] = self._mirrors.pop((rn, fn))
            if r.wr_strobe and not new.wr_strobe:
                drop.append(f"o_{r.name.lower()}_wr")
            if r.rd_strobe and not new.rd_strobe:
                drop.append(f"o_{r.name.lower()}_rd")
            IE.rename_reg_endpoints(self.template, ren)
            IE.remove_reg_endpoints(self.template, drop)
        self.spec.registers[self.spec.registers.index(r)] = new
        self._refresh_regs(new.name)
        self._mark()

    def dup_reg(self):
        if self._locked(self._sel_reg()):
            return
        r = self._sel_reg()
        if not r:
            return
        off = self._next_local_offset()
        if off is None:
            return
        new = copy.deepcopy(r)
        names = {x.name for x in self.spec.registers}
        i = 2
        while f"{r.name}{i}" in names:
            i += 1
        new.name = f"{r.name}{i}"
        new.offset = off
        self.spec.registers.append(new)
        self._refresh_regs(new.name)
        self._mark()

    def del_reg(self):
        if self._sel_block():
            return self.remove_block()
        if self._locked(self._sel_reg()):
            return
        r = self._sel_reg()
        if r and ui.confirm(self, tr("Delete register"), tr("Register {0} and its {1} bit fields will be deleted.").format(r.name, len(r.fields))):
            if self.template is not None:
                IE.remove_reg_endpoints(self.template, self._reg_port_names(r))
                for key in [k for k in self._mirrors if k[0] == r.name]:
                    self._mirrors.pop(key, None)
                if self._has_params():
                    idx = self._raw_reg_index(r)
                    if idx is not None:
                        self.template["registers"].pop(idx)
                        self.registers_from_template()
                        self.template_changed()
                        return
            self.spec.registers.remove(r)
            self._refresh_regs()
            self._mark()

    def move_reg(self, delta):
        r = self._sel_reg()
        if self._locked(r):
            return
        regs = self.spec.regs
        if not r:
            return
        i = regs.index(r)
        j = i + delta
        if 0 <= j < len(regs) and self._block_of(regs[j]) is self._block_of(r) and not self._locked(regs[j]):
            regs[i].offset, regs[j].offset = regs[j].offset, regs[i].offset
            self._refresh_regs(r.name)
            self._mark()

    def repack(self):
        if self._locked():
            return
        off = 0
        for r in [x for x in self.spec.regs if self._block_of(x) is None]:
            r.offset = off
            off += 4 * r.slots
        self._refresh_regs()
        self._mark()

    # ================================================================ field tree
    @staticmethod
    def _key(item):
        """("field", name) | ("values", field) | None"""
        return item.data(0, ROLE) if item else None

    def _field_item(self, item):
        while item is not None and item.parent() is not None:
            item = item.parent()
        return item

    def _selected_field_name(self):
        it = self._field_item(self.fields.currentItem())
        k = self._key(it)
        return k[1] if k else None

    def _sel_field(self):
        r = self._sel_reg()
        name = self._selected_field_name()
        return r, next((f for f in (r.fields if r else []) if f.name == name), None)

    def _find_field_item(self, name):
        return next((it for it in real_items(self.fields) if self._key(it)[1] == name), None)

    def _select_field(self, name):
        it = self._find_field_item(name)
        if it:
            self.fields.setCurrentItem(it)

    def _activate_field(self, name):
        self._select_field(name)
        self.edit_field()

    def _field_selection_changed(self):
        self.bitmap.set_register(self._sel_reg(), self._selected_field_name())

    def _expanded_names(self):
        return {self._key(it)[1] for it in real_items(self.fields) if it.isExpanded()}

    def _refresh_fields(self, select=None, expanded=None):
        r = self._sel_reg()
        self.fields.reg_name = r.name if r else ""
        if expanded is None:
            expanded = self._expanded_names()
        self.add_field_btn.setEnabled(r is not None and not self.fixed_hdl
                                      and not (self._layout and r is not None and self._block_of(r) is not None
                                               and not self._block_of(r)["detached"]))
        self.fields.blockSignals(True)
        self.fields.clear()
        blk = self._sel_block() if hasattr(self, "block_bar") else None
        if hasattr(self, "block_bar"):
            self._show_block_panel(blk)
        if blk is not None:
            self.fields.blockSignals(False)
            self.bitmap.set_register(None)
            return
        if not r:
            self.fields.blockSignals(False)
            self.reg_title.setText(tr("No register"))
            self.reg_title.setToolTip("")
            self.reg_sub.setText(tr("Add a register on the left (Ctrl+R)."))
            self.reg_sub.setToolTip("")
            self.bitmap.set_register(None)
            return
        self.reg_title.setText(f"{r.name}   ·   0x{r.offset:02X}   ·   {r.access}")
        self.reg_title.setToolTip(self.reg_title.text())
        sub_txt = f"Offset 0x{r.offset:02X}  ·  reset 0x{r.reset_value:08X}" + (f"  —  {single_line(r.desc)}" if r.desc else "")
        self.reg_sub.setText(sub_txt)
        self.reg_sub.setToolTip(f"Offset 0x{r.offset:02X}  ·  reset 0x{r.reset_value:08X}" + (f"\n{r.desc}" if r.desc else ""))
        t = theme.manager().tokens
        mono = theme.mono_font()
        target = None
        locked_blk = self._layout and self._block_of(r) is not None and not self._block_of(r)["detached"]
        for f in sorted(r.fields, key=lambda f: -f.lsb):
            kind = f.kind + "".join(f" · {s}" for s, on in (("irq", f.irq), ("sync", f.sync)) if on)
            has_reset = f.kind in ("RW", "CONST") + G.STORED_KINDS
            reset = N.format_value(f.reset, f.width, f.fmt) if has_reset else ""
            ports = (", ".join(G.port_names(r, f)) if f.kind in G.KINDS else "") or "—"
            mref = self.mirror_of(r, f) if self.template is not None else None
            if mref:
                ports = f"= {mref}"
            nval = tr("{0} defined  ▾").format(len(f.values)) if f.values else tr("add  ▸")
            it = QTreeWidgetItem([f.name, f.bits, kind, N.label(f.fmt, f.width), reset, nval, ports,
                                  single_line(f.desc)])
            it.setData(0, ROLE, ("field", f.name))
            for c in (C_BITS, C_RESET, C_PORT):
                it.setFont(c, mono)
            bold = it.font(C_NAME)
            bold.setBold(True)
            it.setFont(C_NAME, bold)
            it.setForeground(C_KIND, QColor(theme.kind_color(f.kind)))
            it.setFont(C_KIND, bold)
            it.setForeground(C_TYPE, QColor(t["muted"]))
            it.setForeground(C_VALUES, QColor(t["muted"] if not f.values else t["accent"]))
            it.setToolTip(C_KIND, G.KIND_HELP.get(f.kind, ""))
            it.setToolTip(C_VALUES, tr("Click: show / hide the value meanings"))
            if self._field_hit(f, self._search()):           # found by the register search
                for c in (C_NAME, C_DESC):
                    it.setBackground(c, theme.manager().color("selection"))
            it.setToolTip(C_DESC, f.desc)
            if has_reset:
                it.setToolTip(C_RESET, "\n".join(f"{a}: {b}" for a, b in N.all_views(f.reset, f.width)))
            self.fields.addTopLevelItem(it)
            if not locked_blk:
                ui.tree_row_actions(self.fields, it, C_ACT, self.edit_field, self.del_field,
                                    edit_tip=tr("Edit bit field"), delete_tip=tr("Delete bit field"))
            if f.name == select:
                target = it
        for it in real_items(self.fields):
            f = next(x for x in r.fields if x.name == self._key(it)[1])
            self._add_value_rows(it, f)
            it.setExpanded(f.name in expanded)
        add_tail_space(self.fields)
        if target is not None:
            self.fields.setCurrentItem(target)
        self.fields.blockSignals(False)
        self.bitmap.set_register(r, select)

    def _add_value_rows(self, parent, f):
        """One child row under the field holding an aligned sub-table of its value descriptions."""
        ch = QTreeWidgetItem([""])
        ch.setData(0, ROLE, ("values", f.name))
        parent.addChild(ch)
        ch.setFirstColumnSpanned(True)
        table = ValueTable(f)
        table.editRequested.connect(lambda v, n=f.name: self.edit_value(n, v))
        table.deleteRequested.connect(lambda v, n=f.name: self.del_value(n, v))
        table.addRequested.connect(lambda n=f.name: self.add_value(n))
        table.setFixedHeight(table.fitted_height())     # the row takes the table's height, no blank below
        ch.setSizeHint(0, QSize(10, table.fitted_height() + 8))
        holder = QWidget()
        hl = QVBoxLayout(holder)
        hl.setContentsMargins(0, 2, 12, 6)
        hl.addWidget(table)
        self.fields.setItemWidget(ch, 0, holder)

    def _item_clicked(self, item, col):
        """Value descriptions open only from their own column ("N tanım ▾" / "ekle ▸")."""
        if col == C_VALUES and self._key(item) and self._key(item)[0] == "field":
            item.setExpanded(not item.isExpanded())

    def _item_double_clicked(self, item, col=0):
        k = self._key(item)
        if not k:
            return
        if k[0] == "field" and col != C_VALUES:
            self.edit_field()

    def _delete_current(self):
        k = self._key(self.fields.currentItem())
        if not k:
            return
        if k[0] == "field":
            self.del_field()

    def _field_menu(self, pos):
        it = self.fields.itemAt(pos)
        k = self._key(it)
        m = QMenu(self)
        r = self._sel_reg()
        free = not self._is_reg_locked(r)
        if k and self._layout and r is not None and self._block_of(r) is not None:
            m.addAction(tr("Mirror"), lambda: self.mirror_to_unplaced(*self._sel_field()))
            m.addSeparator()
        if k:
            m.addAction(tr("Add value meaning"), lambda: self.add_value(k[1]))
            m.addAction(tr("Edit bit field"), self.edit_field).setEnabled(free or bool(self.fixed_hdl))
            m.addAction(tr("Delete bit field"), self.del_field).setEnabled(free)
            m.addAction(tr("Move back to unplaced"), self.unplace_field).setEnabled(free)
            m.addSeparator()
        m.addAction(tr("New bit field"), lambda: self.add_field()).setEnabled(free)
        m.exec(self.fields.viewport().mapToGlobal(pos))

    # ================================================================ field edits
    def _field(self, name):
        r = self._sel_reg()
        return r, next((f for f in (r.fields if r else []) if f.name == name), None)

    def add_field(self, lsb=None):
        if self._locked(self._sel_reg()):
            return
        r = self._sel_reg()
        if not r:
            return
        used = 0
        for f in r.fields:
            used |= f.mask
        if lsb is None:
            lsb = next((b for b in range(32) if not used >> b & 1), 0)
        proto = G.FieldSpec(r.name, 0, 32) if not r.fields else G.FieldSpec(f"BIT{lsb}", lsb)
        if self._has_params():
            idx = self._raw_reg_index(r)
            if idx is not None:
                nf = FieldDialog.ask_template(self, proto, tr("{0}: new bit field").format(r.name), env=self._preview_env())
                if not nf:
                    return
                self.template["registers"][idx].setdefault("fields", []).append(nf)
                self.registers_from_template(select=r.name)
                self._refresh_fields(nf["name"])
                self.template_changed()
                return
        new = FieldDialog.ask(self, proto, tr("{0}: new bit field").format(r.name))
        if not new or self._name_taken({f.name for f in r.fields}, new.name):
            return
        r.fields.append(new)
        self._refresh_regs(r.name)
        self._refresh_fields(new.name)
        self._mark()

    def edit_field(self):
        r, f = self._sel_field()
        if self._locked(r):
            return
        if not f:
            return
        if self._has_params():
            idx = self._raw_reg_index(r)
            if idx is not None:
                raw_fields = self.template["registers"][idx].get("fields", [])
                fi = next((k for k, x in enumerate(raw_fields) if x.get("name") == f.name), None)
                if fi is not None:
                    nf = FieldDialog.ask_template(self, f, f"{r.name}.{f.name}", tpl_field=raw_fields[fi], env=self._preview_env())
                    if not nf:
                        return
                    raw_fields[fi] = nf
                    self.registers_from_template(select=r.name)
                    self._refresh_fields(nf["name"])
                    self.template_changed()
                    return
        new = FieldDialog.ask(self, f, f"{r.name}.{f.name}", doc_only=bool(self.fixed_hdl))
        if not new or self._name_taken({x.name for x in r.fields}, new.name, f.name):
            return
        if self.template is not None:
            old_ports = G.port_names(r, f) if f.kind in G.KINDS else []
            new_ports = G.port_names(r, new) if new.kind in G.KINDS else []
            if old_ports != new_ports:
                if (old_ports and new_ports and old_ports[0][:2] == new_ports[0][:2]):
                    IE.rename_reg_endpoints(self.template, {old_ports[0]: new_ports[0]})
                    if len(old_ports) > 1:
                        IE.remove_reg_endpoints(self.template, old_ports[1:])
                else:
                    IE.remove_reg_endpoints(self.template, old_ports)
            if new.name != f.name and (r.name, f.name) in self._mirrors:
                self._mirrors[(r.name, new.name)] = self._mirrors.pop((r.name, f.name))
        expanded = self._expanded_names()
        if f.name in expanded:
            expanded.add(new.name)
        r.fields[r.fields.index(f)] = new
        self._refresh_regs(r.name)
        self._refresh_fields(new.name, expanded)
        self._mark()

    def del_field(self):
        r, f = self._sel_field()
        if self._locked(r):
            return
        if f and ui.confirm(self, tr("Delete bit field"), tr("Bit field {0}.{1} will be deleted.").format(r.name, f.name)):
            if self.template is not None and f.kind in G.KINDS:
                IE.remove_reg_endpoints(self.template, G.port_names(r, f))
                self._mirrors.pop((r.name, f.name), None)
            if self._has_params():
                idx = self._raw_reg_index(r)
                if idx is not None:
                    raw_fields = self.template["registers"][idx].get("fields", [])
                    fi = next((k for k, x in enumerate(raw_fields) if x.get("name") == f.name), None)
                    if fi is not None:
                        raw_fields.pop(fi)
                        self.registers_from_template(select=r.name)
                        self.template_changed()
                        return
            r.fields.remove(f)
            self._refresh_regs(r.name)
            self._mark()

    def _store_value(self, f, new, old=None):
        if any(e.value == new.value and e is not old for e in f.values):
            QMessageBox.warning(self, self.title, tr("{0} is already defined").format(N.format_value(new.value, f.width, value_fmt(f))))
            return False
        if old is None:
            f.values.append(new)
        else:
            f.values[f.values.index(old)] = new
        f.values.sort(key=lambda e: e.value)
        return True

    def _after_value_change(self, f):
        expanded = self._expanded_names() | {f.name}
        self._refresh_fields(f.name, expanded)
        self._mark()

    def add_value(self, field_name):
        _, f = self._field(field_name)
        if not f:
            return
        used = {e.value for e in f.values}
        nxt = next((v for v in range(1 << min(f.width, 16)) if v not in used), 0)
        new = ValueDialog.ask(self, EnumValue(nxt), f.width, KIND_READS.get(f.kind, True),
                              KIND_WRITES.get(f.kind, True), f.fmt)
        if new and (new.read or new.write) and self._store_value(f, new):
            self._after_value_change(f)

    def edit_value(self, field_name, value):
        _, f = self._field(field_name)
        e = next((x for x in (f.values if f else []) if x.value == value), None)
        if not e:
            return
        new = ValueDialog.ask(self, e, f.width, KIND_READS.get(f.kind, True), KIND_WRITES.get(f.kind, True), f.fmt)
        if new and self._store_value(f, new, e):
            self._after_value_change(f)

    def del_value(self, field_name, value):
        _, f = self._field(field_name)
        e = next((x for x in (f.values if f else []) if x.value == value), None)
        if e:
            f.values.remove(e)
            self._after_value_change(f)


    # ================================================================ unplaced bit fields
    def _refresh_unplaced(self, select=()):
        t = theme.manager().tokens
        mono = theme.mono_font()
        self.unplaced.clear()
        for i, f in enumerate(self.spec.unplaced):
            it = QTreeWidgetItem([f.name, str(f.width), f.kind, f.desc])
            it.setData(0, ROLE, i)
            it.setFont(1, mono)
            it.setForeground(2, QColor(theme.kind_color(f.kind)))
            it.setForeground(3, QColor(t["muted"]))
            it.setToolTip(0, tr("{0}: {1} bits {2}\n{3}\nDrag: onto the bit map or a register").format(f.name, f.width, f.kind, f.desc))
            self.unplaced.addTopLevelItem(it)
            ui.tree_row_actions(self.unplaced, it, 4, self.edit_unplaced, self.delete_unplaced,
                                edit_tip=tr("Edit bit field"), delete_tip=tr("Delete bit field"))
            if i in select:
                it.setSelected(True)
        add_tail_space(self.unplaced)
        self._update_place_buttons()
        n = len(self.spec.unplaced)
        self.unp_title.setText(tr("UNPLACED BIT FIELDS ({0})").format(n) if n else tr("UNPLACED BIT FIELDS"))

    def _sel_unplaced(self):
        return sorted(it.data(0, ROLE) for it in self.unplaced.selectedItems())

    def _unplaced_menu(self, pos):
        m = QMenu(self)
        if self._sel_unplaced():
            r = self._sel_reg()
            if r:
                m.addAction(tr("Place in register {0}").format(r.name), self.place_selected)
            m.addAction(tr("Place in new register"), lambda: self.place_selected(new_register=True))
            if len(self._sel_unplaced()) == 1:
                m.addAction(tr("Edit…"), self.edit_unplaced)
            m.addAction(tr("Change type…"), self.retype_unplaced)
            m.addSeparator()
            m.addAction(tr("Delete"), self.delete_unplaced)
        m.exec(self.unplaced.viewport().mapToGlobal(pos))

    def delete_unplaced(self):
        if self._locked():
            return
        idx = self._sel_unplaced()
        if not idx:
            return
        drop = set(idx)
        self.spec.unplaced = [f for i, f in enumerate(self.spec.unplaced) if i not in drop]
        self._refresh_unplaced()
        self._mark()
        blk = self._sel_block()
        if blk is not None:
            self._show_block_panel(blk)

    def edit_unplaced(self):
        if self._locked():
            return
        idx = self._sel_unplaced()
        if len(idx) != 1:
            return
        i = idx[0]
        f = self.spec.unplaced[i]
        new = FieldDialog.ask(self, f, tr("Unplaced: {0}").format(f.name))
        if not new:
            return
        if new.name != f.name and any(x.name == new.name for j, x in enumerate(self.spec.unplaced) if j != i):
            QMessageBox.warning(self, self.title, tr("The name “{0}” is already in the unplaced list.").format(new.name))
            return
        new.lsb = 0
        self.spec.unplaced[i] = new
        self._refresh_unplaced({i})
        self._mark()

    def clear_unplaced(self):
        if self._locked():
            return
        if self.spec.unplaced and ui.confirm(self, tr("Delete unplaced"),
                                             tr("{0} unplaced bit fields will be deleted.").format(len(self.spec.unplaced))):
            self.spec.unplaced = []
            self._refresh_unplaced()
            self._mark()
            blk = self._sel_block()
            if blk is not None:
                self._show_block_panel(blk)

    def retype_unplaced(self):
        if self._locked():
            return
        idx = self._sel_unplaced()
        if not idx:
            return
        cur_kind = self.spec.unplaced[idx[0]].kind
        cur_idx = G.EDITOR_KINDS.index(cur_kind) if cur_kind in G.EDITOR_KINDS else 0
        kind, ok = QInputDialog.getItem(self, tr("Bit field type"), tr("Type:"), list(G.EDITOR_KINDS),
                                        cur_idx, False)
        if ok:
            for i in idx:
                f = self.spec.unplaced[i]
                f.kind = kind
                if kind not in ("RW", "CONST") + G.STORED_KINDS:
                    f.reset = 0
                if kind not in G.FLAG_KINDS:
                    f.irq = False
                if kind != "RO":
                    f.sync = False
            self._refresh_unplaced(set(idx))
            self._mark()

    def _update_place_buttons(self):
        """Keep button labels compact so selecting unplaced fields never resizes the right pane."""
        n, r = len(self._sel_unplaced()), self._sel_reg()
        if n:
            self.place_btn.setText(tr("Place ({0})").format(n))
            self.place_btn.setToolTip(
                tr("Place {0} bit fields on the free bits of register {1}").format(n, r.name) if r
                else tr("Place in bit field (select a register)"))
            self.place_new_btn.setText(tr("New register ({0})").format(n))
            self.place_new_btn.setToolTip(tr("Place {0} bit fields in a new register").format(n))
        else:
            self.place_btn.setText(tr("Place in register"))
            self.place_btn.setToolTip(
                tr("Put the selected ones on the free bits of the selected register (double-click works too)"))
            self.place_new_btn.setText(tr("Place in new register"))
            self.place_new_btn.setToolTip(
                tr("Put the selected ones in new registers; more are added for those that do not fit"))
        self.place_btn.setEnabled(bool(n and r) and not self._is_reg_locked(r))
        self.place_new_btn.setEnabled(bool(n) and not self.fixed_hdl)

    def place_selected(self, new_register=False):
        if self._locked():
            return
        idx = self._sel_unplaced()
        if not idx:
            return
        r = None if new_register else self._sel_reg()
        if self._locked(r):
            return
        self._place(idx, r)

    def _drop_on_bitmap(self, idx, lsb):
        r = self._sel_reg()
        if r is not None:
            self._place(idx, r, lsb)

    def _drop_on_register(self, idx, reg_name):
        if isinstance(reg_name, str) and reg_name.startswith("b:"):
            return
        r = next((x for x in self.spec.registers if x.name == reg_name), None) if reg_name else None
        self._place(idx, r)

    def _wire_placed_field(self, reg, field, core_ep):
        """Connect placed `reg.field` back to its originating core port in `self.template["connect"]`."""
        if self.template is None or not core_ep or field.kind not in G.KINDS:
            return
        pnames = G.port_names(reg, field)
        if not pnames:
            return
        inst = self.ip_steps.inst
        base = IE._strip_slice(core_ep)
        core_dir = None
        if inst is not None:
            core_dir = next((v[0] for k, v in inst.ends.items() if k.lower() == base.lower()), None)
        IE.connect_core_to_reg(self.template, core_ep, pnames[0], core_dir)

    def _detach_field_from_template(self, r, f):
        """Remove `r.f` from template connections / mirrors and return `(core_ep, mirror_ref)`."""
        mref = self.mirror_of(r, f) or ""
        self._mirrors.pop((r.name, f.name), None)
        core_ep = ""
        if self.template is not None and f.kind in G.KINDS:
            removed = IE.remove_reg_endpoints(self.template, G.port_names(r, f))
            if removed:
                core_ep = removed[0][0]
        return core_ep, mref

    def _new_register(self, stem=None):
        """A register at the next free offset, named `stem` (or REG<n> after its word address)."""
        off = self._next_local_offset()
        if off is None:
            return None
        names = {r.name.upper() for r in self.spec.registers}
        stem = stem or f"REG{off // 4}"
        if stem.lower() in G.VERILOG_KEYWORDS or stem.lower() in G.VHDL_KEYWORDS:
            stem = f"{stem}_REG"
        name, k = stem, 2
        while name.upper() in names:
            name, k = f"{stem}_{k}", k + 1
        reg = G.RegSpec(name, off)
        self.spec.registers.append(reg)
        return reg

    def _place_new(self, fields):
        """Fields into new registers, in order: each register takes fields while they fit, then the
        next one is opened. A register that ends up with a single field is named after it (a 32-bit
        field gives its own register); the others are REG<n>."""
        span = lambda lo, w: ((1 << w) - 1) << lo
        made, cur, used, placed, wired = [], None, 0, [], []
        for f in fields:
            start = None if cur is None else next((b for b in range(33 - f.width) if not used & span(b, f.width)),
                                                  None)
            if start is None:
                cur = self._new_register()
                if cur is None:
                    break
                used, start = 0, 0
                made.append(cur)
            new = copy.deepcopy(f)
            core_ep = new.core_port
            new.core_port = ""
            new.lsb = start
            cur.fields.append(new)
            used |= span(start, f.width)
            placed.append(f)
            if core_ep:
                wired.append((cur, new, core_ep))
        for reg in made:                       # single-field registers take the field's name
            if len(reg.fields) == 1:
                stem = reg.fields[0].name
                if stem.lower() in G.VERILOG_KEYWORDS or stem.lower() in G.VHDL_KEYWORDS:
                    stem = f"{stem}_REG"
                names = {r.name.upper() for r in self.spec.registers if r is not reg}
                name, k = stem, 2
                while name.upper() in names:
                    name, k = f"{stem}_{k}", k + 1
                reg.name = name
        for reg, new, core_ep in wired:
            self._wire_placed_field(reg, new, core_ep)
        self.spec.unplaced = [f for f in self.spec.unplaced if not any(f is p for p in placed)]
        self._refresh_regs(made[-1].name if made else None)
        self._refresh_unplaced()
        self._mark()
        if placed:
            self.status(tr("{0} bit fields placed in {1} new registers:").format(len(placed), len(made)).rstrip()
                        + " " + ", ".join(r.name for r in made))

    def _place(self, indexes, reg, lsb=None):
        """Move unplaced fields into `reg` (None: new registers, see _place_new), side by side from
        bit `lsb` when it is given and free, otherwise at the first free bits. Names are kept unique
        in the register (NAME_2 …)."""
        if self._locked(reg):
            return
        fields = [self.spec.unplaced[i] for i in sorted(set(indexes)) if 0 <= i < len(self.spec.unplaced)]
        if not fields:
            return
        if reg is None:
            return self._place_new(fields)
        used = 0
        for f in reg.fields:
            used |= f.mask
        span = lambda lo, w: ((1 << w) - 1) << lo
        placed, failed, pos, renamed = [], [], lsb, []
        for f in fields:
            w = f.width
            start = None
            if pos is not None and pos + w <= 32 and not used & span(pos, w):
                start = pos
            if start is None and lsb is None:     # a drop on the bit map goes exactly where shown
                start = next((b for b in range(33 - w) if not used & span(b, w)), None)
            if start is None:
                failed.append(f)
                continue
            new = copy.deepcopy(f)
            core_ep = new.core_port
            new.core_port = ""
            new.lsb = start
            names = {x.name.upper() for x in reg.fields}
            base, k = new.name, 2
            while new.name.upper() in names:
                new.name, k = f"{base}_{k}", k + 1
            if new.name != base:
                renamed.append(f"{base} → {new.name}")
            reg.fields.append(new)
            self._wire_placed_field(reg, new, core_ep)
            used |= span(start, w)
            placed.append(f)
            if pos is not None:
                pos = start + w
        self.spec.unplaced = [f for f in self.spec.unplaced if not any(f is p for p in placed)]
        self._refresh_regs(reg.name if reg in self.spec.registers else None)
        if placed:
            self._refresh_fields(placed[-1].name if not renamed else None)
        self._refresh_unplaced()
        self._mark()
        msg = tr("{0} bit fields placed in register {1}").format(len(placed), reg.name) if placed else ""
        if renamed:
            msg += tr(" · renamed:").rstrip() + " " + ", ".join(renamed)
        if msg:
            self.status(msg)
        if failed:
            QMessageBox.information(self, self.title, tr("in register {0}").format(reg.name).rstrip() + " "
                                    + (tr("the bits dropped on are in use:") if lsb is not None else tr("no room:")).rstrip()
                                    + " " + ", ".join(f"{f.name} ({f.width} bit)" for f in failed)
                                    + tr(". They stay in the unplaced list."))

    def unplace_field(self, reg_name=None, field_name=None):
        """Take a placed field (the selected one, or reg_name.field_name) back to the unplaced list."""
        if self._locked():
            return
        if field_name is None:
            r, f = self._sel_field()
        else:
            r = next((x for x in self.spec.registers if x.name == reg_name), None)
            f = next((x for x in (r.fields if r else []) if x.name == field_name), None)
        if not f or self._locked(r):
            return
        core_ep, mref = self._detach_field_from_template(r, f)
        r.fields.remove(f)
        moved = copy.deepcopy(f)
        moved.lsb = 0
        moved.core_port = core_ep
        moved.mirror = mref
        self.spec.unplaced.append(moved)
        self._refresh_regs(r.name)
        self._refresh_unplaced({len(self.spec.unplaced) - 1})
        self._mark()
        self.status(tr("{0}.{1} moved to unplaced").format(r.name, f.name))

    def _list_drag_started(self, name):
        """A field dragged from the list lands centred on the cursor on the bit map."""
        _r, f = self._field(name)
        self.bitmap._grab = (f.width - 1) // 2 if f else 0

    def _move_to_register(self, from_reg, name, to_reg):
        """A placed field dropped on another register (None: below the registers -> a new one)."""
        if self._locked():
            return
        if isinstance(to_reg, str) and to_reg.startswith("b:"):
            return
        src = next((r for r in self.spec.registers if r.name == from_reg), None)
        f = next((x for x in (src.fields if src else []) if x.name == name), None)
        if f is None:
            return
        dst = next((r for r in self.spec.registers if r.name == to_reg), None) if to_reg else None
        if self._locked(src, dst):
            return
        if dst is not None:                    # no room there: the field stays where it is
            used = 0
            for x in dst.fields:
                used |= x.mask
            if not any(not used & (((1 << f.width) - 1) << b) for b in range(33 - f.width)):
                QMessageBox.information(self, self.title, tr("No room for {1} ({2} bits) in register {0}; the field stays in register {3}.").format(dst.name, f.name, f.width, src.name))
                return
        core_ep, mref = self._detach_field_from_template(src, f)
        src.fields.remove(f)
        moved = copy.deepcopy(f)
        moved.lsb = 0
        moved.core_port = core_ep
        moved.mirror = mref
        self.spec.unplaced.append(moved)
        self._place([len(self.spec.unplaced) - 1], dst)

    def _move_field(self, name, lsb):
        """A placed field dragged on the bit map to a free position."""
        if self._locked():
            return
        r, f = self._field(name)
        if not f or self._locked(r):
            return
        old = f.bits
        f.lsb = lsb
        self._refresh_regs(r.name)
        self._refresh_fields(f.name)
        self._mark()
        self.status(f"{r.name}.{f.name}: {old} → {f.bits}")

    # ================================================================ theme
    def _paint_legend(self):
        for dot in self.legend:
            k = dot.property("kind")
            dot.setText(f"<span style='color:{theme.kind_color(k)}'>■</span> {k}")

    def on_theme(self):
        self.issues.retint()
        self._paint_legend()
        self._refresh_param_bar()
        self._refresh_regs()                   # list colours (the tail space row) follow the theme
        self._refresh_unplaced()

    # ================================================================ project sync
    def on_project_replaced(self):
        if self.dirty:
            if self.origin and self.origin[0] == "project":
                self.origin = None
            self._show_origin()
            return
        self.origin = None
        self.spec = G.ModuleSpec()
        self._set_clean()
        self._start()

    def on_project_modified(self):
        """Another tool changed the project: follow the IP being edited (rename, library update)."""
        if not self.origin or self.origin[0] != "project":
            return self._show_origin()
        ip = self.ctx.project.get_ip(self.origin[1])
        if ip is None:
            self.origin = None
            self._mark()
        elif not self.dirty:
            reg, fld = self._sel_reg(), self._selected_field_name()
            self._open_ip(ip.name)
            if reg:
                self._refresh_regs(reg.name)
                if fld:
                    self._select_field(fld)
        self._show_origin()
        self._refresh_spec_window()             # the base follows the address map

    # ================================================================ opening
    def can_close(self):
        return self._confirm_discard()

    def _confirm_discard(self):
        if not self.dirty:
            return True
        r = ui.ask_save(self, self.title, tr("The register map “{0}” has unsaved changes.").format(self.spec.module))
        if r == "save":
            return self.save()
        return r == "discard"

    def _raise(self):
        win = self.window()
        win.showNormal()
        win.raise_()
        win.activateWindow()

    def _plain_template(self, spec):
        """Convert a plain `ModuleSpec` into a 0-core `IPDefinition` dict for the unified editor."""
        return spec.to_dict()

    def _open_ip(self, name):
        ip = self.ctx.project.get_ip(name)
        if ip is None:
            return False
        base = self.ctx._project_dir() or ROOT
        if W.is_ip_definition(ip.regspec):
            self.template = copy.deepcopy(ip.regspec)
            self.ip_steps.base_dir = base
            self.spec = self._elaborated(self.template, {})
        else:
            self.spec = G.spec_from_ipblock(ip)
            self.template = self._plain_template(self.spec)
        self._layout, self._mirrors, self._elab_failed = [], {}, False
        self.ip_steps.set_template(self.template, base)
        self.origin = ("project", name)
        self._set_clean()
        self._load_spec()
        return True

    def edit_project_ip(self, name, reg=None, field=None):
        """Open a project IP definition (called by the other tools); optionally select a register
        and a bit field."""
        if not (self.origin == ("project", name) and self.dirty):
            if not self._confirm_discard():
                return False
            if not self._open_ip(name):
                QMessageBox.warning(self, self.title, tr("“{0}” is not an IP definition of the project.").format(name))
                return False
        if reg:
            if self._search():
                self.search_ed.clear()          # the register asked for must not be filtered out
            self._refresh_regs(reg)
            if field:
                self._select_field(field)
        self._raise()
        self.status(tr("{0} opened").format(name))
        return True

    def load_spec(self, spec, origin="", library="", template=None, base_dir=""):
        """Open a register map or IP definition handed over by another tool."""
        if not self._confirm_discard():
            return False
        base = base_dir or ROOT
        if template is not None and W.is_ip_definition(template):
            self.template = copy.deepcopy(template)
            self.ip_steps.base_dir = base
            self.spec = self._elaborated(self.template, {})
        else:
            self.spec = spec
            self.template = self._plain_template(spec)
        self._mirrors, self._elab_failed = {}, False
        self.ip_steps.set_template(self.template, base)
        # from a library: "Kaydet" writes back into that library
        self.origin = ("library", library) if library else (("other", origin) if origin else None)
        self.source_lib = library
        self._set_clean()
        self._load_spec()
        self._raise()
        self.status(tr("{0} opened").format(self.spec.module) + (f" ({origin})" if origin else ""))
        return True

    def choose_ip(self):
        if not self._confirm_discard():
            return
        name = self.pick_ip(tr("IP whose register map to open"), tr("Select an IP of the project or of an open library. A library IP is brought into the project first."))
        if name:
            self._open_ip(name)
            self.status(tr("{0} opened").format(name))

    def new_spec(self):
        if self._confirm_discard():
            self.spec, self.origin = G.ModuleSpec(), None
            self.template = self._plain_template(self.spec)
            self._layout, self._mirrors, self._elab_failed = [], {}, False
            self.ip_steps.set_template(self.template, self.outdir or ROOT)
            self._set_clean()
            self._load_spec()

    def open_spec(self):
        if not self._confirm_discard():
            return
        start = self.origin[1] if self.origin and self.origin[0] == "file" else (self.outdir or ROOT)
        path, _ = QFileDialog.getOpenFileName(self, tr("Open register spec"), os.path.dirname(start)
                                              if os.path.isfile(start) else start, SPEC_FILTER)
        if not path:
            return
        try:
            with open(path, encoding="utf-8") as fh:
                raw = json.load(fh)
            if isinstance(raw, dict) and is_ip_definition(raw):
                self.ip_steps.base_dir = os.path.dirname(path)     # blocks and cores are relative to it
                spec = self._elaborated(raw, {})
                self.template = raw
            else:
                spec = G.ModuleSpec.load(path)
                self.template = self._plain_template(spec)
        except Exception as exc:  # noqa: BLE001 - shown to the user
            return self.error(tr("Could not open"), exc)
        self.spec = spec
        self.origin, self.outdir = ("file", path), os.path.dirname(path)
        self.ip_steps.set_template(self.template, os.path.dirname(path))
        self._set_clean()
        self._load_spec()
        self.status(tr("Opened: {0}").format(path))

    # ================================================================ saving
    # The register map remembers where it was saved (self.origin): the project, an IP library or a
    # .regspec.json file. "Kaydet" writes there; "Farklı kaydet" picks another place and remembers it.
    def save(self):
        o = self.origin
        if o and o[0] == "project":
            return self._save_project(self.spec.module or o[1])
        if o and o[0] == "library":
            lib = next((x for x in self.ctx.libraries if x.name == o[1]), None)
            if lib is not None:
                return self._save_library(lib, self.spec.version)
        if o and o[0] == "file":
            d = self.template_dict() if self.template is not None else {}
            return self._save_template(o[1]) if W.is_ip_definition(d) else self._save_file(o[1])
        return self.save_as()

    def save_as(self, select=None):
        from axil_studio.tools.ip_library import SaveAsDialog
        o = self.origin or ("", "")
        current = o[1] if o[0] == "project" and self.ctx.project.get_ip(o[1]) else None
        prev = self.ctx.project.get_ip(current) if current else None
        path = o[1] if o[0] == "file" else os.path.join(self.outdir or ROOT, f"{self.spec.module}.regspec.json")
        if select not in ("project", "library", "file"):      # also the `checked` a button / action passes
            select = o[0] if o[0] in ("project", "library", "file") else ("file" if self.template is not None else "project")
        res = SaveAsDialog.ask(self, self.ctx, self.spec.module or "my_ip_axil", self.spec.version, current,
                               prev.source if prev else self.source_lib, path, select)
        if not res:
            return False
        if res[0] == "project":
            return self._save_project(res[1], ask=False)
        if res[0] == "library":
            return self._save_library(res[1], res[2])
        if self.template is not None and W.is_ip_definition(self.template_dict()):
            return self._save_template(res[1])
        return self._save_file(res[1])

    def _errors_ok(self, where):
        errs = self._validate()
        return not errs or ui.confirm(self, self.title, tr("The register map has {0} errors (status bar). Save it {1} anyway? HDL can only be generated once the errors are fixed.").format(len(errs), where), ok=tr("Save"))

    def _set_name(self, name):
        """The name chosen in a save dialog is the IP's name."""
        if self.template is not None:
            self.template["module"] = name
        if name != self.spec.module:
            self.spec.module = name
            self._loading = True
            self.name_ed.setText(name)
            self._loading = False
            self.history.push(self._snapshot())

    def _save_project(self, name, ask=False):
        """Store the register map as a project IP definition (instances in the address map follow it)."""
        if not self._errors_ok(tr("to the project")):
            return False
        old = self.origin[1] if self.origin and self.origin[0] == "project" else None
        if old and not self.ctx.project.get_ip(old):
            old = None
        if ask:
            from axil_studio.tools.ip_library import ProjectSaveDialog
            name = ProjectSaveDialog.ask(self, self.ctx, self.spec.module or "my_ip_axil", old)
            if not name:
                return False
        elif old and name != old and self.ctx.project.get_ip(name) is not None:
            if not ui.confirm(self, self.title,
                              tr("The project has an IP named “{0}”. Replace its register map with this one?").format(name),
                              ok=tr("Replace")):
                return False
        self._set_name(name)
        prev = self.ctx.project.get_ip(old or name)
        if self.fixed_hdl and prev is not None and prev.name == name:
            ip = self._docs_into(prev)          # ready-made HDL: only the documentation changes
        elif self.template is not None and W.is_ip_definition(self.template_dict()):
            d = self.template_dict()
            d["module"] = name
            proj_dir = self.ctx._project_dir()
            if proj_dir and self.ip_steps.base_dir:
                d = SRC.rebase_regspec(d, self.ip_steps.base_dir, proj_dir)
            base_dir = proj_dir or self.ip_steps.base_dir or ROOT
            ip = W.to_ipblock(d, base_dir=base_dir, name=name, source=prev.source if prev else self.source_lib)
            self.template = copy.deepcopy(d)
            self.ip_steps.template = self.template
            self.ip_steps.base_dir = base_dir
            self.ip_steps.rebuild()
        else:
            ip = G.to_ipblock(copy.deepcopy(self.spec), 0, with_spec=True)
            ip.source = prev.source if prev else self.source_lib
        replaced = self.ctx.put_ip(ip, self.tool_id, old_name=old)
        self.origin = ("project", name)
        self._set_clean()
        self._show_origin()
        self.status(tr("{0} {1} in the project").format(name, tr("updated") if replaced else tr("added"))
                    + (f" ({old} → {name})" if old and old != name else ""))
        return True

    def _docs_into(self, prev):
        """A copy of the project IP `prev` with this map's descriptions, data types and value meanings
        (its registers, generator, sources and the rest stay as they are)."""
        from axil_studio.core.model import EnumValue
        ip = copy.deepcopy(prev)
        ip.desc = self.spec.desc
        ip.panel = self.spec.panel
        regs = {r.name: r for r in self.spec.regs}
        for r in ip.registers:
            sr = regs.get(r.name)
            if sr is None:
                continue
            r.desc = sr.desc
            fields = {f.name: f for f in sr.fields}
            for f in r.fields:
                sf = fields.get(f.name)
                if sf is not None:
                    f.desc, f.fmt = sf.desc, sf.fmt
                    f.values = [EnumValue(e.value, e.read, e.write) for e in sf.values]
        return ip

    def save_to_project(self):
        """Into the project, asking for the name (used where a project IP is required)."""
        return self._save_project(self.spec.module, ask=True)

    def _save_library(self, lib, version):
        if not self._errors_ok(tr("to the library")):
            return False
        if self.template is not None and W.is_ip_definition(self.template_dict()):
            d = self.template_dict()
            d["ip_version"] = version
            lib_dir = os.path.dirname(os.path.abspath(lib.path)) if getattr(lib, "path", None) else ""
            src_dir = self.ip_steps.base_dir or ROOT
            if lib_dir:
                d = SRC.rebase_regspec(d, src_dir, lib_dir)
            base_dir = lib_dir or src_dir
            ip = W.to_ipblock(d, base_dir=base_dir, name=self.spec.module, source=lib.name)
            ip.version = version
            try:
                replaced = self.ctx.store_in_library(lib, ip, d, source_dir=base_dir)
            except OSError as exc:
                self.error(tr("Could not store in the library"), exc)
                return False
            self.template = copy.deepcopy(d)
            self.ip_steps.template = self.template
            self.ip_steps.base_dir = base_dir
            self.ip_steps.rebuild()
            if version != self.spec.version:
                self.spec.version = version
                self._loading = True
                self.version_ed.setText(version)
                self._loading = False
            self.history.push(self._snapshot())
            self.origin, self.source_lib = ("library", lib.name), lib.name
            self._set_clean()
            self._show_origin()
            self.status(tr("{0} {1}: {3} in the library {2}").format(
                self.spec.module, version, lib.name, tr("updated") if replaced else tr("saved")))
            return True
        spec = copy.deepcopy(self.spec)
        spec.version = version                    # the version chosen there is the IP's version
        try:
            replaced = self.ctx.store_in_library(lib, G.to_ipblock(copy.deepcopy(spec), 0), spec.to_dict())
        except OSError as exc:
            self.error(tr("Could not store in the library"), exc)
            return False
        if version != self.spec.version:
            self.spec.version = version
            self._loading = True
            self.version_ed.setText(version)
            self._loading = False
            self.history.push(self._snapshot())
        self.origin, self.source_lib = ("library", lib.name), lib.name
        self._set_clean()
        self._show_origin()
        self.status(tr("{0} {1}: {3} in the library {2}").format(self.spec.module, version, lib.name, tr("updated") if replaced else tr("saved")))
        return True

    def _save_file(self, path):
        try:
            self.spec.save(path)
        except OSError as exc:
            self.error(tr("Could not save"), exc)
            return False
        self.outdir = os.path.dirname(path)
        self.origin = ("file", path)
        self._set_clean()
        self._show_origin()
        self.status(tr("Saved: {0}").format(path))
        return True

    # ================================================================ IP definition (ip_editor.py)
    # An IP definition (a register map template with parameters, core, pins and connections) is kept
    # as a dict; the register page shows it elaborated for the check settings.
    def _elaborated(self, d, values):
        """The register map of template `d` for `values` (empty where it cannot be built: the steps
        list the problems)."""
        self._layout = []
        self._elab_failed = False
        try:
            names, _ = W.resolve(d, values)
            params = {p["name"] for p in T.parameters(d)}
            if d.get("blocks") or W._has_mirror(d):
                from types import SimpleNamespace
                hold = SimpleNamespace(blocks=[])
                plain = W.compose(d, names, self.ip_steps.base_dir, hold)
                spec = G.ModuleSpec.from_dict({k: v for k, v in plain.items() if k not in T.TEMPLATE_KEYS})
                self._layout = hold.blocks
                return spec
            spec, _ = T.elaborate(d, {k: v for k, v in names.items() if k in params}, d.get("module"),
                                  extra={k: v for k, v in names.items() if k not in params})
            return spec
        except Exception:  # noqa: BLE001 - shown as the build's errors in the steps
            self._elab_failed = True
            plain = {k: v for k, v in d.items() if k not in T.TEMPLATE_KEYS and k != "registers"}
            plain["format"] = G.SPEC_FORMAT
            return G.ModuleSpec.from_dict(dict(plain, registers=[]))

    def _leave_template(self):
        self.template = None
        self._layout, self._mirrors, self._elab_failed = [], {}, False
        self.ip_steps.set_template(None)

    def _template_locked(self):
        return self._locked(self._sel_reg()) if self._layout else False

    def new_ip(self):
        """A new IP: an empty definition whose Source step asks for the core's VHDL file."""
        if not self._confirm_discard():
            return
        self.spec, self.origin = G.ModuleSpec(), None
        self.template = None
        self._layout, self._mirrors, self._elab_failed = [], {}, False
        self.make_ip()
        self.dirty = False
        self._load_spec()

    def leave_ip(self):
        """Switch to 0-core register map mode while staying inside the unified 4-step editor."""
        if self.template is None:
            self.template = self._plain_template(self.spec)
        self.template.pop("core", None)
        self.template["generate"] = "regs"
        self.ip_steps.rebuild()
        self.ip_steps.go(IE.STEP_REGS)
        self._show_origin()

    def sync_unplaced_from_template(self):
        """Refresh `self.spec.unplaced` from `self.template["unplaced"]` without touching placed registers."""
        if self.template is None:
            return
        self.spec.unplaced = [G.FieldSpec.from_dict(u) for u in self.template.get("unplaced", []) or []]
        self._refresh_unplaced()
        self._validate()

    def registers_from_template(self, select=None):
        """A step added registers to the definition: show the register list again from it."""
        self.spec = self._elaborated(self.template, self.ip_steps.preview)
        self._mirrors = {}
        self._show_spec_widgets()
        if select:
            self._refresh_regs(select)

    def make_ip(self):
        """Ensure an empty core placeholder exists and open the Source step."""
        if self.template is None:
            d = self.spec.to_dict()
            d.update({"core": {"entity": "", "sources": [], "generics": {}}, "pins": [], "connect": []})
            self.template = d
            base = os.path.dirname(self.origin[1]) if self.origin and self.origin[0] == "file" else (self.outdir or ROOT)
            self.ip_steps.set_template(d, base)
        else:
            self.template.setdefault("core", {"entity": "", "sources": [], "generics": {}})
            self.template.setdefault("pins", [])
            self.template.setdefault("connect", [])
            self.ip_steps.rebuild()
        self.dirty = True
        self._show_origin()
        self.ip_steps.go(0)

    def template_changed(self):
        """A step changed the IP definition: rebuild, show the registers again, mark unsaved."""
        d = self.template
        cur = self.spec.to_dict()
        if cur.get("unplaced"):
            d["unplaced"] = cur["unplaced"]
        else:
            d.pop("unplaced", None)
        if T.has_register_formulas(d):
            self.spec = self._elaborated(d, self.ip_steps.preview)
            self._show_spec_widgets()
        elif not self._elab_failed:
            if self._layout or W._has_mirror(d) or self._mirrors or any(
                    getattr(f, "mirror", None) for r in self.spec.registers for f in r.fields):
                self._split_registers(d)
                self._mirrors = {}
            else:
                d["registers"] = cur["registers"]
        self._update_lock()
        self.ip_steps.rebuild()
        self.history.push(self._snapshot())
        self.dirty = True
        self._show_origin()

    def template_dict(self):
        """The IP definition as it is saved: the template with the form's name / version / description
        and, for a map without formulas, the registers as edited here."""
        d = dict(self.template)
        cur = self.spec.to_dict()
        for k in ("module", "version", "desc", "ip_version", "panel"):
            if k in cur:
                d[k] = cur[k]
        if cur.get("unplaced"):
            d["unplaced"] = cur["unplaced"]
        else:
            d.pop("unplaced", None)
        if not self._elab_failed and not T.has_register_formulas(self.template):
            if self._layout or self._mirrors or W._has_mirror(d) or any(
                    getattr(f, "mirror", None) for r in self.spec.registers for f in r.fields):
                if d.get("blocks"):
                    d["blocks"] = [dict(b) for b in d["blocks"]]
                self._split_registers(d)
            else:
                d["registers"] = cur["registers"]
        return d

    def _save_template(self, path=None):
        o = self.origin
        if path is None and o and o[0] == "file":
            path = o[1]
        if path is None:
            start = os.path.join(self.outdir or ROOT, f"{self.spec.module or 'my_ip'}.regspec.json")
            path, _ = QFileDialog.getSaveFileName(self, tr("Save the IP definition"), start, SPEC_FILTER)
            if not path:
                return False
        d = self.template_dict()
        new_dir = os.path.dirname(os.path.abspath(path))
        if self.ip_steps.base_dir and new_dir:
            d = SRC.rebase_regspec(d, self.ip_steps.base_dir, new_dir)
        try:
            with open(path, "w", encoding="utf-8", newline="\n") as fh:
                json.dump(d, fh, ensure_ascii=False, indent=1)
                fh.write("\n")
        except OSError as exc:
            self.error(tr("Could not save"), exc)
            return False
        self.template = d
        self.ip_steps.template = self.template
        self.ip_steps.base_dir = new_dir
        self.ip_steps.rebuild()
        self.outdir = os.path.dirname(path)
        self.origin = ("file", path)
        self._set_clean()
        self._show_origin()
        self.status(tr("Saved: {0}").format(path))
        return True

    # ================================================================ other tools
    def export_xlsx(self):
        if not regmap_xlsx.available():
            return self.error(tr("Could not export"), tr("openpyxl is not installed"))
        errs = self.spec.validate()
        if errs:
            QMessageBox.warning(self, self.title, tr("The register map has errors. Fix the errors shown in the status bar and try again."))
            return
        folder = os.path.dirname(self.ctx.path or "") or ROOT
        path, _ = QFileDialog.getSaveFileName(self, tr("Register map (Excel)"),
                                              os.path.join(folder, f"{self.spec.module}_regmap.xlsx"), "Excel (*.xlsx)")
        if not path:
            return
        base = 0
        if self.origin and self.origin[0] == "project" and self.ctx.project.get_ip(self.origin[1]) is not None:
            base = H.ip_base(self.ctx.project, self.origin[1])
        try:
            G.export_xlsx(self.spec, path, base)
        except (OSError, RuntimeError) as exc:
            return self.error(tr("Could not export"), exc)
        self.status(tr("Exported to Excel: {0} (base {1}; can be changed in the yellow cell of the Summary sheet)").format(path, f"0x{base:08X}"))

    def open_in_hdl_generator(self):
        """The HDL Generator shows (and exports) the slaves of the IPs placed in the address map."""
        if not (self.origin and self.origin[0] == "project" and self.ctx.project.get_ip(self.origin[1]) is not None):
            return QMessageBox.information(self, self.title, tr(
                "The HDL Generator makes the HDL of the project's IPs that are placed in the address map. "
                "Save this register map to the project and place it with “Add to address map” first."))
        if self.dirty:
            self.status(tr("Not saved yet: the HDL Generator shows the register map saved in the project"))
        w = self.open_tool("hdlgen")
        if not w.page.show_group(self.origin[1]):
            self.status(tr("{0} is not placed in the address map, so it is not exported").format(self.origin[1]))
