"""UART-to-AXI Debug Bridge: register access on the board over the ZipCPU hexbus bridge.

The address map comes from the project (every IP instance of the System Builder with its
IP's register map); IPs that are not in the project can be added here for debugging only, from a
register spec, another project file or an IP library, and any address can be accessed raw.
Register maps and project addresses are not edited here: the Register Map Editor and the
System Builder open for that. Every bit field gets an input that matches its data type and kind: a number box
in the field's format, a switch for booleans, a list for defined values, a button for PULSE
commands and for clearing W1C flags.

An IP whose register map names an IP interface (IPBlock.panel, e.g. the UART interface of
axiluart_phy) opens it from here: the interface is a separate application found through its
manifest; it connects to this page's local service and works through this page's connection and
request queue (see axil_studio.interfaces).
"""

import collections
import copy
import csv
import datetime
import os
import time

from PySide6.QtCore import QRectF, QSettings, Qt, QTimer, Signal
from PySide6.QtGui import (QAction, QBrush, QColor, QFont, QFontMetrics, QKeySequence, QPainter, QPalette, QPen)
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QComboBox, QFileDialog, QFrame,
                               QGridLayout, QHBoxLayout, QHeaderView, QInputDialog, QLabel, QLineEdit, QMenu,
                               QMessageBox, QPlainTextEdit, QSizePolicy, QSpinBox, QSplitter, QStyle,
                               QStyledItemDelegate, QStyleOptionViewItem, QTabWidget, QTableWidget,
                               QTableWidgetItem, QToolButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from axil_studio.core import addrmap
from axil_studio.core import arbiter as A
from axil_studio.core import axilgen as G
from axil_studio.core import hexbus
from axil_studio.core import numfmt as N
from axil_studio import ROOT, icons, theme, ui
from axil_studio import interfaces as ifc
from axil_studio.interfaces import host as ifhost
from axil_studio.i18n import language
from axil_studio.dialogs import BaseDialog, CustomValueDialog, FieldMapDialog
from axil_studio.tools.base import ToolPage
from axil_studio.core.model import KIND_READS, KIND_WRITES
from axil_studio.core.model import (Field, IPBlock, Project, Register, hex32, load_config, parse_int, save_config,
                   single_line)
from axil_studio.i18n import tr

BAUDS = ["115200", "230400", "460800", "921600", "1000000", "2000000"]
LOG_LINES = 2000
HISTORY_MAX = 50000          # samples kept per watched register
HISTORY_SHOWN = 500          # newest samples listed in the history view
ROLE = Qt.ItemDataRole.UserRole
T_TIME, T_SRC, T_OP, T_TARGET, T_ADDR, T_REG, T_DATA, T_RTT, T_ST = range(9)
TRAFFIC_ROWS = 3000
TXN_LOG = 20000              # transactions kept for the traffic window (all of them, quiet ones too)
HEALTH_MS = 1000             # board state refresh
RECONNECT_MS = 1500          # auto reconnect: look for the lost port this often
SEARCH_MAX = 200
PING_IDLE_S = 3.0            # ping the bridge after this long without an answer (link idle)
# field table columns
F_NAME, F_BITS, F_KIND, F_TYPE, F_READ, F_WRITE, F_MEAN = range(7)


def _kb(n):
    return f"{n / 1024:.1f} kB" if n >= 1024 else f"{n} B"


def _ago(s):
    return f"{s:.1f} s" if s < 10 else (f"{s:.0f} s" if s < 120 else f"{s / 60:.0f} min")


def raw_ip(addr):
    """A one-register IP for raw access to any address."""
    return IPBlock(tr("Raw address"), addr & ~3, "", [Register("DATA", 0, "RW", 0, tr("32-bit access to any address"),
                                                         [Field("DATA", 0, 32, "", "", [], "hex")])])


CHIP = Qt.ItemDataRole.UserRole + 7     # (label, fill, ink, border[, small]): a coloured tag in a list cell
ACCESS = ("RW", "RO", "WO", "PULSE", "W1C")


def acc_color(acc, t=None):
    t = t or theme.manager().tokens
    return t.get(f"acc_{acc}", t["muted"])


def block_tag(kind, t=None):
    """(label, fill, ink, border) of a block kind in the block tree."""
    t = t or theme.manager().tokens
    pal = {"SEQ": "blk_bridge", "IP": "blk_ip", "SUB": "blk_xbar", "EXT": "blk_ext"}[kind]
    return (kind, t[pal], t[pal + "_t"], t[pal + "_b"], True)


def source_chip(src, t=None):
    """Colours of a traffic source: each screen its own, the IP interfaces a block colour by name."""
    t = t or theme.manager().tokens
    if src == tr("Live watch"):
        pal = "blk_ext"
    elif src in (tr("Register panel"), tr("Debug Bridge"), tr("Read all"), "Studio"):
        return (src, t["accent_soft"], t["accent"], t["busy_b"])
    else:
        name = src.split("·")[-1].strip()
        pal = ("blk_master", "blk_bridge", "blk_xbar", "blk_ip")[sum(map(ord, name)) % 4]
    return (src, t[pal], t[pal + "_t"], t[pal + "_b"])


def _scaled(font, k):
    """A copy of `font`, k times its size (the style sheet sets sizes in pixels, fonts in points)."""
    f = QFont(font)
    if f.pointSizeF() > 0:
        f.setPointSizeF(max(6.0, f.pointSizeF() * k))
    elif f.pixelSize() > 0:
        f.setPixelSize(max(8, round(f.pixelSize() * k)))
    return f


class _ChipDelegate(QStyledItemDelegate):
    """Draws the CHIP role of a cell as a rounded tag: before the cell's text, or (when the tag
    is the text) in its place."""

    def paint(self, p, option, index):
        chip = index.data(CHIP)
        if not chip:
            return super().paint(p, option, index)
        label, fill, ink, edge = chip[:4]
        small = len(chip) > 4 and chip[4]
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        text = opt.text
        opt.text = ""
        w = opt.widget
        style = w.style() if w else QApplication.style()
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, opt, p, w)
        r = style.subElementRect(QStyle.SubElement.SE_ItemViewItemText, opt, w)
        f = _scaled(opt.font, 0.74 if small else 1.0)
        if small:
            f.setBold(True)
        else:
            f.setWeight(QFont.Weight.DemiBold)
        fm = QFontMetrics(f)
        cw = max(28 if small else 0, fm.horizontalAdvance(label) + (10 if small else 14))
        cw = min(cw, max(10, r.width() - 4))
        h = fm.height() + (1 if small else 2)
        box = QRectF(r.left() + 2, r.center().y() - h / 2 + 1, cw, h)
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(QColor(edge), 1))
        p.setBrush(QColor(fill))
        p.drawRoundedRect(box, 3, 3)
        p.setFont(f)
        p.setPen(QColor(ink))
        p.drawText(box, Qt.AlignmentFlag.AlignCenter,
                   fm.elidedText(label, Qt.TextElideMode.ElideRight, int(box.width()) - 2))
        if text and text != label:
            p.setFont(opt.font)
            fg = index.data(Qt.ItemDataRole.ForegroundRole)
            p.setPen(fg.color() if isinstance(fg, QBrush) else opt.palette.color(QPalette.ColorRole.Text))
            rest = r.adjusted(int(cw) + 8, 0, 0, 0)
            p.drawText(rest, int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                       QFontMetrics(opt.font).elidedText(text, Qt.TextElideMode.ElideRight, rest.width()))
        p.restore()


class _BitGrid(QWidget):
    """The 32 bits of a register: bit numbers, the value (what will be written; bits that differ
    from the value read in the highlight colour) and the bit fields under it."""

    ROW = 18

    def __init__(self, parent=None):
        super().__init__(parent)
        self.reg = self.read = self.staged = None
        self.setMinimumHeight(self.ROW * 3 + 2)
        self.setMaximumHeight(self.ROW * 3 + 2)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set(self, reg, read, staged):
        self.reg, self.read, self.staged = reg, read, staged
        self.setVisible(reg is not None)
        self.update()

    def paintEvent(self, _ev):
        reg = self.reg
        if reg is None:
            return
        t = theme.manager().tokens
        p = QPainter(self)
        mono = _scaled(theme.mono_font(), 0.8)
        p.setFont(mono)
        W = self.width() - 1
        cw = W / 32.0
        R = self.ROW
        owner = {}
        fields = sorted(reg.fields, key=lambda f: -f.lsb)
        for i, f in enumerate(fields):
            for b in range(f.lsb, f.lsb + f.width):
                owner[b] = i
        val = self.staged if self.staged is not None else self.read
        diff = (self.staged ^ self.read) if (self.staged is not None and self.read is not None) else 0
        for col in range(32):
            b = 31 - col
            x0, x1 = round(col * cw), round((col + 1) * cw)
            cell = QRectF(x0, 0, x1 - x0, R)
            p.fillRect(cell, QColor(t["surface2"]))
            p.setPen(QColor(t["muted"]))
            p.drawText(cell, Qt.AlignmentFlag.AlignCenter, str(b))
            cell = QRectF(x0, R, x1 - x0, R)
            if b not in owner:
                p.fillRect(cell, QColor(t["row"]))
                p.setPen(QColor(t["bit_off"]))
                p.drawText(cell, Qt.AlignmentFlag.AlignCenter, "·")
            elif (diff >> b) & 1:
                p.fillRect(cell, QColor(t["highlight"]))
                p.setPen(QColor("#FFFFFF"))
                p.drawText(cell, Qt.AlignmentFlag.AlignCenter, str((val >> b) & 1))
            else:
                on = val is not None and (val >> b) & 1
                p.fillRect(cell, QColor(t["bit_on"] if on else t["surface"]))
                p.setPen(QColor(t["accent"] if on else t["muted"]))
                p.drawText(cell, Qt.AlignmentFlag.AlignCenter, "—" if val is None else str(int(bool(on))))
        # separators: every bit faintly, every nibble stronger
        for col in range(1, 32):
            x = round(col * cw)
            p.setPen(QColor(t["border"] if col % 4 == 0 else t["hover"]))
            p.drawLine(x, 0, x, 2 * R)
        p.setPen(QColor(t["border"]))
        p.drawLine(0, R, W, R)
        p.drawLine(0, 2 * R, W, 2 * R)
        # field bar
        pal = ("blk_ip", "blk_xbar", "blk_master", "blk_bridge")
        col = 0
        while col < 32:
            b = 31 - col
            i = owner.get(b)
            end = col
            while end + 1 < 32 and owner.get(31 - (end + 1)) == i:
                end += 1
            x0, x1 = round(col * cw), round((end + 1) * cw)
            cell = QRectF(x0, 2 * R + 1, x1 - x0, R)
            if i is None:
                p.fillRect(cell, QBrush(QColor(t["border"]), Qt.BrushStyle.BDiagPattern))
            else:
                k = pal[i % 4]
                p.fillRect(cell, QColor(t[k]))
                p.setPen(QColor(t[k + "_t"]))
                p.drawText(cell.adjusted(2, 0, -2, 0), Qt.AlignmentFlag.AlignCenter,
                           QFontMetrics(mono).elidedText(fields[i].name, Qt.TextElideMode.ElideRight,
                                                         int(cell.width()) - 4))
                p.setPen(QColor(t["surface"]))
                p.drawLine(x1, 2 * R + 1, x1, 3 * R + 1)
            col = end + 1
        p.setPen(QColor(t["border"]))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(0, 0, W, 3 * R + 1)
        p.end()


class _ConnState(QLabel):
    """The board state text of the connection box; its state colours the whole box."""

    STATES = {"off": "", "accent": "busy", "ok": "ok", "err": "err"}

    def __init__(self, box):
        super().__init__()
        self.setObjectName("ConnState")
        self.box = box

    def set(self, text, state=""):
        self.setText(text)
        self.box.setProperty("state", self.STATES.get(state, ""))
        theme.repolish(self.box)
        for w in self.box.findChildren(QLabel):
            theme.repolish(w)


def _sum_box(title, accent=False):
    box = QFrame()
    box.setObjectName("SumBox")
    if accent:
        box.setProperty("accent", "true")
    lay = QVBoxLayout(box)
    lay.setContentsMargins(8, 3, 8, 4)
    lay.setSpacing(0)
    head = QLabel(title.upper())
    head.setProperty("role", "sumHead")
    lay.addWidget(head)
    return box, lay


class _ClickPill(ui.Pill):
    """Status badge that can be clicked."""
    clicked = Signal()

    def __init__(self, text="", state=""):
        super().__init__(text, state)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def mousePressEvent(self, ev):
        if ev.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(ev)


class DebugBridgePage(ToolPage):
    tool_id = "debug"
    title = "UART-to-AXI Debug Bridge"
    short_title = "UART-to-AXI Debug Bridge"
    subtitle = tr("Read and write AXI4-Lite registers on hardware over UART.")
    description = tr("Register access on hardware through a UART hexbus bridge, organized by the project's address map: decoded register views, periodic reads and a built-in simulator for work without a board.")
    icon_name = "debug"
    hub_text = tr("Read and write registers on hardware")

    _log = Signal(str, str)
    _txn_sig = Signal(object)               # hexbus transaction (worker thread -> GUI)
    connection_changed = Signal(bool)       # for IP interfaces

    def __init__(self, ctx, parent=None):
        super().__init__(ctx, parent)
        self.link = hexbus.HexbusLink(log_cb=self._log.emit)
        self.link.source = tr("Debug Bridge")
        self.bus = ui.Async(self)
        self.ip = self.reg = None
        self.read_value = None        # last value read from the board
        self.staged = None            # value that tr("Write") will write
        self.last_written = {}        # address -> value (base for write-only registers)
        self.raw = raw_ip(0x00000000)
        self.group = None             # "project" | "extra" | "raw"
        self.reads = {}               # address -> (value, "HH:MM:SS", source): last value read, any screen
        self.prev_reads = {}          # address -> the value read before that one
        self.watch = []               # live watch rows: dict(key, value, changed, read, count, flash)
        self.config = []              # config rows: dict(group, ip, reg, value)
        self.cfg_path = None
        self.cfg_edit = None          # config row loaded into the register panel
        self._polling = False
        self.poll_timer = QTimer(self)
        self.poll_timer.timeout.connect(self._poll)
        self._loading = False
        self.service = None           # local service of the IP interfaces (started on first use)
        self.ifaces = {}              # interface id -> interfaces.Interface (found on disk)
        self._exclusive = None        # IP interface holding the whole link (e.g. line capture)
        self.arbiter = A.Arbiter()    # locks of the IP interfaces (the service shares it)
        self.arbiter.listeners.append(self._locks_changed)
        self._watch_paused = False
        self._was_connected = False

        # ---- connection bar: port, baud, and what is at the other end right now
        # (in the tool's own bar, right after its name: one bar on top)
        conn = QWidget()
        row = QHBoxLayout(conn)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        sep = QFrame()
        sep.setObjectName("ActionSep")
        sep.setFixedHeight(22)
        row.addWidget(sep)
        row.addSpacing(4)
        row.addWidget(ui.label("Port", "muted"))
        self.port_cb = QComboBox()
        self.port_cb.setMinimumWidth(160)
        row.addWidget(self.port_cb)
        self.refresh_btn = QToolButton()
        self.refresh_btn.setProperty("variant", "ghost")
        self.refresh_btn.setToolTip(tr("Refresh ports"))
        self.refresh_btn.clicked.connect(self.refresh_ports)
        row.addWidget(self.refresh_btn)
        row.addSpacing(10)
        row.addWidget(ui.label(tr("Baud"), "muted"))
        self.baud_cb = QComboBox()
        self.baud_cb.setEditable(True)
        self.baud_cb.addItems(BAUDS)
        self.baud_cb.setCurrentText("115200")
        self.baud_cb.setMinimumWidth(110)
        row.addWidget(self.baud_cb)
        row.addSpacing(10)
        self.conn_btn = ui.button(tr("Connect"), "plug", "primary", self.toggle_connection)
        row.addWidget(self.conn_btn)
        row.addSpacing(14)
        self.conn_box = QFrame()
        self.conn_box.setObjectName("ConnBox")
        self.conn_box.setFixedHeight(32)
        cb = QHBoxLayout(self.conn_box)
        cb.setContentsMargins(10, 4, 12, 4)
        cb.setSpacing(10)
        self.conn_pill = _ConnState(self.conn_box)
        cb.addWidget(self.conn_pill)
        self.conn_info = QLabel("")
        self.conn_info.setFont(theme.mono_font())
        cb.addWidget(self.conn_info)
        self.conn_pill.set("● " + tr("Not connected"), "off")
        row.addWidget(self.conn_box)
        self.conn_box.setCursor(Qt.CursorShape.PointingHandCursor)
        self.conn_box.setToolTip(tr("Connection details"))
        self.conn_box.installEventFilter(self)
        self.header.lay.insertWidget(self.header.lay.indexOf(self.header.cmds_w), conn)
        self.lock_pill = _ClickPill("", "warn")
        self.lock_pill.clicked.connect(self._lock_menu)
        self.lock_pill.hide()
        self.header.add_right(self.lock_pill)
        self._board = "closed"          # closed | checking | ok | silent
        self._pinging = False
        self.health_timer = QTimer(self)
        self.health_timer.setInterval(HEALTH_MS)
        self.health_timer.timeout.connect(self._health_tick)
        # the port went away: open it again (same port, same baud) as soon as it is back
        self.auto_reconnect = QSettings().value("debug_bridge/auto_reconnect", True, type=bool)
        self.reconnect_timer = QTimer(self)
        self.reconnect_timer.setInterval(RECONNECT_MS)
        self.reconnect_timer.timeout.connect(self._try_reconnect)
        self._reconnecting = False
        self._lost = None                 # dict(port, baud, watch, tries, dropped) while the port is lost
        self.board_id = None              # dict(label, addr, expected, value, err) once read after connecting
        self._id_checked = False

        split = QSplitter(Qt.Orientation.Horizontal)
        split.setChildrenCollapsible(False)

        # ---- left: blocks (subsystems and IPs) and the search over everything
        left = ui.Card(tr("Blocks"), margins=10, spacing=6)
        self.blocks_info = left.add_action(ui.label("", "muted"))
        more = QToolButton()
        more.setProperty("variant", "ghost")
        more.setToolTip(tr("Extra IPs, raw address access"))
        more.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.more_btn = left.add_action(more)
        more_menu = QMenu(self)
        add_menu = more_menu.addMenu(tr("Add extra IP"))
        add_menu.setToolTip(tr("An IP that is not in the project, for debugging only (to add an IP to the project: System Builder)"))
        add_menu.addAction(tr("From a register spec (.regspec.json)…"), self.add_from_spec)
        add_menu.addAction(tr("From another project file (.axproj.json)…"), self.add_from_project)
        add_menu.addAction(tr("From an IP library…"), self.add_from_library)
        self.remove_act = more_menu.addAction(tr("Remove extra IP"), self.remove_extra)
        more_menu.addSeparator()
        more_menu.addAction(tr("Raw address access…"), self.open_raw)
        more_menu.addSeparator()
        more_menu.addAction(tr("IP interface folders…"), self.interface_folders)
        more.setMenu(more_menu)
        self.search_ed = QLineEdit()
        self.search_ed.setPlaceholderText(tr("Search block / register / field / 0xADDR"))
        self.search_ed.setClearButtonEnabled(True)
        self.search_ed.textChanged.connect(self._search)
        self.search_ed.returnPressed.connect(self._search_enter)
        self.search_ed.installEventFilter(self)
        left.lay.addWidget(self.search_ed)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels([tr("Name"), tr("Base"), tr("Regs")])
        self.tree.setUniformRowHeights(True)
        self.tree.setIndentation(12)
        self.tree.setItemDelegateForColumn(0, _ChipDelegate(self.tree))
        hdr = self.tree.header()
        hdr.setStretchLastSection(False)
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.tree.currentItemChanged.connect(self._select_block)
        self.tree.itemDoubleClicked.connect(self._tree_double_click)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._tree_menu)
        left.lay.addWidget(self.tree, 1)
        self.results = QTreeWidget()          # search results (instead of the blocks while searching)
        self.results.setHeaderLabels([tr("Match"), tr("In"), tr("Address")])
        self.results.setRootIsDecorated(False)
        self.results.setUniformRowHeights(True)
        rh = self.results.header()
        rh.setStretchLastSection(False)
        rh.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        rh.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        rh.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.results.setColumnHidden(2, True)     # the address is in the tooltip: the panel is narrow
        self.results.itemActivated.connect(self._open_result)
        self.results.itemClicked.connect(self._open_result)
        self.results.hide()
        left.lay.addWidget(self.results, 1)
        left.setMinimumWidth(290)
        split.addWidget(left)

        # ---- middle: the registers of the selected block
        mid = ui.Card(margins=10, spacing=6)
        self.crumb = ui.label("", "muted")
        mid.lay.addWidget(self.crumb)
        brow = QHBoxLayout()
        brow.setSpacing(6)
        self.block_title = ui.label(tr("Select a block"), "cardTitle")
        brow.addWidget(self.block_title, 1)
        self.panel_btn = ui.button(tr("IP interface"), "external", None, lambda: self.open_panel(),
                                   tr("Open the IP's own interface (it uses this connection)"))
        self.panel_btn.hide()
        brow.addWidget(self.panel_btn, 0, Qt.AlignmentFlag.AlignTop)
        self.read_all_btn = ui.button(tr("Read all"), "read", None, self.read_all,
                                      tr("Read every readable register of this block"))
        brow.addWidget(self.read_all_btn, 0, Qt.AlignmentFlag.AlignTop)
        mid.lay.addLayout(brow)
        self.block_sub = ui.label("", "muted")
        self.block_sub.setProperty("mono", "true")
        mid.lay.addWidget(self.block_sub)
        self.reg_filter = QLineEdit()
        self.reg_filter.setPlaceholderText(tr("Filter registers and fields"))
        self.reg_filter.setClearButtonEnabled(True)
        self.reg_filter.textChanged.connect(self._filter_regs)
        mid.lay.addWidget(self.reg_filter)
        self.regs = QTreeWidget()
        self.regs.setHeaderLabels([tr("Register"), tr("Ofs"), tr("Acc"), tr("Reset"), tr("Value"), ""])
        self.regs.setRootIsDecorated(False)
        self.regs.setUniformRowHeights(True)
        self.regs.setAlternatingRowColors(True)
        gh = self.regs.header()
        gh.setStretchLastSection(False)
        gh.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        gh.setMinimumSectionSize(36)
        for c in range(1, 5):
            gh.setSectionResizeMode(c, QHeaderView.ResizeMode.ResizeToContents)
        gh.setSectionResizeMode(5, QHeaderView.ResizeMode.Fixed)
        self.regs.setColumnWidth(5, 18)
        self.regs.headerItem().setToolTip(5, tr("In live watch"))
        self.regs.currentItemChanged.connect(self._select)
        self.regs.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.regs.customContextMenuRequested.connect(self._regs_menu)
        mid.lay.addWidget(self.regs, 1)
        mid.setMinimumWidth(450)
        split.addWidget(mid)
        self._block = None                # (group, name) whose registers are listed
        self._regs_timer = QTimer(self)
        self._regs_timer.setSingleShot(True)
        self._regs_timer.setInterval(120)
        self._regs_timer.timeout.connect(self._update_reg_values)

        # ---- right: tabs: register · live watch · config
        right = ui.Card(margins=0)
        self.rtabs = ui.DetachableTabs(self.title)
        right.lay.addWidget(self.rtabs)
        self.reg_card = QWidget()
        self.reg_card.lay = QVBoxLayout(self.reg_card)
        self.reg_card.lay.setContentsMargins(16, 14, 16, 14)
        self.reg_card.lay.setSpacing(10)
        top = QHBoxLayout()
        top.setSpacing(8)
        self.reg_title = ui.label(tr("Select a register"), "cardTitle")
        top.addWidget(self.reg_title)
        self.reg_addr = ui.label("", "muted")
        self.reg_addr.setFont(theme.mono_font())
        top.addWidget(self.reg_addr)
        self.access_pill = QLabel("")
        self.access_pill.hide()
        top.addWidget(self.access_pill)
        top.addStretch(1)
        self.stamp = ui.label("", "muted")
        top.addWidget(self.stamp)
        self.reg_card.lay.addLayout(top)
        self.reg_desc = ui.label(tr("Select a register in the list."), "muted", wrap=True)
        self.reg_card.lay.addWidget(self.reg_desc)

        # raw address row (only for raw address access)
        self.raw_row = QWidget()
        rr = QHBoxLayout(self.raw_row)
        rr.setContentsMargins(0, 0, 0, 0)
        rr.addWidget(ui.label(tr("Address"), "muted"))
        self.raw_ed = QLineEdit(hex32(self.raw.base))
        self.raw_ed.setProperty("mono", "true")
        self.raw_ed.setMaximumWidth(160)
        self.raw_ed.editingFinished.connect(self._raw_addr_changed)
        rr.addWidget(self.raw_ed)
        rr.addStretch(1)
        self.reg_card.lay.addWidget(self.raw_row)
        self.raw_row.hide()

        # read · to write · reset · diff
        self.sum_row = QWidget()
        sums = QGridLayout(self.sum_row)
        sums.setContentsMargins(0, 0, 0, 0)
        sums.setHorizontalSpacing(6)
        mono_b = theme.mono_font()
        mono_b.setBold(True)
        box, lay = _sum_box(tr("Read"))
        self.read_lbl = QLabel("—")
        self.read_lbl.setFont(mono_b)
        self.read_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lay.addWidget(self.read_lbl)
        sums.addWidget(box, 0, 0)
        box, lay = _sum_box(tr("To write"), accent=True)
        self.value_ed = QLineEdit()
        self.value_ed.setFont(mono_b)
        self.value_ed.setPlaceholderText("0x00000000")
        self.value_ed.returnPressed.connect(self.write_reg)
        self.value_ed.textEdited.connect(self._value_edited)
        lay.addWidget(self.value_ed)
        sums.addWidget(box, 0, 1)
        box, lay = _sum_box(tr("Reset"))
        self.reset_lbl = QLabel("—")
        self.reset_lbl.setFont(theme.mono_font())
        lay.addWidget(self.reset_lbl)
        sums.addWidget(box, 0, 2)
        box, lay = _sum_box(tr("Diff"))
        self.diff_lbl = QLabel("—")
        self.diff_lbl.setFont(theme.mono_font())
        self.diff_lbl.setProperty("role", "sumDiff")
        self.diff_lbl.setToolTip(tr("Bits that the write changes (to write XOR read)"))
        lay.addWidget(self.diff_lbl)
        sums.addWidget(box, 0, 3)
        for c in range(4):
            sums.setColumnStretch(c, 1)
        self.reg_card.lay.addWidget(self.sum_row)
        self.bits = _BitGrid()
        self.bits.hide()
        self.reg_card.lay.addWidget(self.bits)

        vrow = QHBoxLayout()
        vrow.setSpacing(8)
        self.read_btn = ui.button(tr("Read value"), "read", None, self.read_reg, "F5")
        vrow.addWidget(self.read_btn)
        self.write_btn = ui.button(tr("Write"), "write", "primary", self.write_reg, tr("Write the whole register (Ctrl+Enter)"))
        vrow.addWidget(self.write_btn)
        self.reset_btn = ui.button(tr("Revert"), None, "ghost", self._reset_staged, tr("Reset the value to write to the value read"))
        vrow.addWidget(self.reset_btn)
        vrow.addStretch(1)
        self.watch_btn = ui.button(tr("Watch"), None, "ghost", lambda: self.add_watch([self._cur_key()]),
                                   tr("Add this register to live watch"))
        vrow.addWidget(self.watch_btn)
        self.cfg_btn = ui.button(tr("Add to config"), None, "ghost", self.config_from_panel,
                                 tr("Add the value to write to the config list"))
        vrow.addWidget(self.cfg_btn)
        vrow.addSpacing(8)
        vrow.addWidget(ui.label(tr("Display"), "muted"))
        self.view_cb = QComboBox()
        self.view_cb.addItem(tr("Data type"), "")
        for key, text in N.BASE_FORMATS:
            if key not in ("ufix", "sfix", "enum"):
                self.view_cb.addItem(text, key)
        self.view_cb.setToolTip(tr("How bit field values are shown. Default: the data type set in the Register Map Editor"))
        self.view_cb.currentIndexChanged.connect(lambda *_: self._fill_fields())
        vrow.addWidget(self.view_cb)
        self.reg_card.lay.addLayout(vrow)

        self.fields = QTableWidget(0, 7)
        self.fields.setHorizontalHeaderLabels([tr("Bit field"), tr("Bits"), tr("Type"), tr("Data type"), tr("Read"), tr("To write"),
                                               tr("Meaning")])
        self.fields.verticalHeader().setVisible(False)
        self.fields.verticalHeader().setDefaultSectionSize(38)
        self.fields.setShowGrid(False)
        self.fields.setAlternatingRowColors(True)
        self.fields.setSelectionMode(QTableWidget.SelectionMode.NoSelection)
        self.fields.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.fields.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.fields.customContextMenuRequested.connect(self._field_menu_at)
        self.reg_card.lay.addWidget(self.fields, 1)
        self.rtabs.addTab(self.reg_card, "Register")
        self.watch_tab = self._build_watch_tab()
        self.cfg_tab = self._build_config_tab()
        self.rtabs.addTab(self.watch_tab, tr("Live watch"))
        self.rtabs.addTab(self.cfg_tab, "Config")
        split.addWidget(right)
        split.setStretchFactor(2, 1)
        split.setStretchFactor(0, 0)
        split.setStretchFactor(1, 0)
        split.setSizes([310, 470, 820])

        # ---- bottom: traffic: every transaction with its source, direction and target block
        log_card = ui.Card(tr("Traffic"), margins=10, spacing=6)
        self.traffic_info = log_card.add_action(ui.label("", "muted"))
        self.bg_chk = QCheckBox(tr("Background reads"))
        self.bg_chk.setToolTip(tr("Also list the quiet reads: live watch, periodic reads of the IP interfaces"))
        log_card.add_action(self.bg_chk)
        log_card.add_action(ui.button(tr("Clear"), None, "ghost", self.clear_traffic))
        log_card.add_action(ui.button(tr("Expand"), "external", "ghost", self.open_traffic,
                                      tr("Traffic window: filters, pause, export, the detail of a transaction")))
        self.ttabs = QTabWidget()
        self.ttabs.setDocumentMode(True)
        self.traffic = QTreeWidget()
        self.traffic.setHeaderLabels([tr("Time"), tr("Source"), tr("Op"), tr("Target block"), tr("Address"),
                                      tr("Register · fields"), tr("Data"), "RTT", tr("St")])
        self.traffic.setRootIsDecorated(False)
        self.traffic.setUniformRowHeights(True)
        self.traffic.setAlternatingRowColors(True)
        th = self.traffic.header()
        th.setStretchLastSection(False)
        for c in range(9):
            th.setSectionResizeMode(c, QHeaderView.ResizeMode.Interactive)
        th.setSectionResizeMode(T_REG, QHeaderView.ResizeMode.Stretch)
        for c, w in ((T_TIME, 104), (T_SRC, 150), (T_OP, 74), (T_TARGET, 170), (T_ADDR, 92), (T_DATA, 150),
                     (T_RTT, 58), (T_ST, 40)):
            self.traffic.setColumnWidth(c, w)
        self.traffic.setItemDelegateForColumn(T_SRC, _ChipDelegate(self.traffic))
        self.traffic.itemDoubleClicked.connect(self._traffic_goto)
        self.ttabs.addTab(self.traffic, tr("Transactions"))
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setProperty("mono", "true")
        self.log.setMaximumBlockCount(LOG_LINES)
        self.ttabs.addTab(self.log, tr("Raw log"))
        log_card.lay.addWidget(self.ttabs, 1)
        self._txn_buf = []
        self._txn_count = 0
        self.txn_log = collections.deque(maxlen=TXN_LOG)   # every transaction, for the traffic window
        self._txn_seq = 0
        self._last_txn_t = None
        self._raw_pending = []            # hexbus log lines since the last transaction
        self.views = {}                   # open windows: traffic / connection / clients
        self._port_lost = None            # (time, error) when the port went away
        self.reset_counters()
        self._txn_sig.connect(self._txn_in)
        self.link.txn_cb = self._txn_sig.emit
        self._txn_timer = QTimer(self)
        self._txn_timer.setSingleShot(True)
        self._txn_timer.setInterval(80)
        self._txn_timer.timeout.connect(self._flush_traffic)
        self._addr_index = []             # (lo, hi, group, ip, path) of every block, for the traffic

        vsplit = QSplitter(Qt.Orientation.Vertical)
        vsplit.setChildrenCollapsible(True)
        vsplit.addWidget(split)
        vsplit.addWidget(log_card)
        vsplit.setStretchFactor(0, 1)
        vsplit.setSizes([620, 220])
        self.body.addWidget(vsplit, 1)
        self.status_strip = QFrame()
        self.status_strip.setObjectName("StatusStrip")
        sl = QHBoxLayout(self.status_strip)
        sl.setContentsMargins(0, 0, 0, 0)
        sl.setSpacing(0)
        self.st = {}
        for k in ("port", "proto", "board", "bytes", "load", "watch", "clients"):
            lb = QLabel("")
            self.st[k] = lb
            sl.addWidget(lb)
            if k in ("load", "watch", "clients"):
                lb.setCursor(Qt.CursorShape.PointingHandCursor)
                lb.setToolTip(tr("Link clients"))
                lb.installEventFilter(self)
            elif k in ("port", "proto", "board", "bytes"):
                lb.setCursor(Qt.CursorShape.PointingHandCursor)
                lb.setToolTip(tr("Connection details"))
                lb.installEventFilter(self)
        sl.addStretch(1)
        self.body.addWidget(self.status_strip)
        self._load_mark = None          # (monotonic, tx+rx bytes) of the last link load sample
        self._load = 0.0

        self._log.connect(self._append_log)
        self.refresh_interfaces()
        self.refresh_ports()
        self._fill_tree()
        self._update_controls()
        self.on_theme()
        self._update_status()

    # ================================================================ menus
    def build_menus(self, menubar):
        m = menubar.addMenu("&Debug")
        win = self.window()
        for text, slot, key in ((tr("Connect / disconnect"), self.toggle_connection, "Ctrl+K"),
                                (tr("Read register"), self.read_reg, "F5"),
                                (tr("Write register"), self.write_reg, "Ctrl+Return"),
                                (tr("Refresh ports"), self.refresh_ports, None),
                                (None, None, None),
                                (tr("Find register / field…"), self.focus_search, "Ctrl+F"),
                                (tr("Read all registers of the block"), self.read_all, None),
                                (tr("Raw address access…"), self.open_raw, None),
                                (None, None, None),
                                (tr("Add IP: from a register spec…"), self.add_from_spec, None),
                                (tr("Add IP: from a project file…"), self.add_from_project, None)):
            if text is None:
                m.addSeparator()
                continue
            a = QAction(text, win)
            a.triggered.connect(slot)
            if key:
                a.setShortcut(QKeySequence(key))
            m.addAction(a)
        m.addSeparator()
        m.addAction(tr("IP interface folders…"), self.interface_folders)
        m.addSeparator()
        m.addAction(tr("Traffic window…"), self.open_traffic)
        m.addAction(tr("Connection details…"), self.open_connection)
        m.addAction(tr("Link clients…"), self.open_clients)
        m.addAction(tr("Clear traffic"), self.clear_traffic)
        m.addSeparator()
        a = QAction(tr("Auto reconnect"), win)
        a.setCheckable(True)
        a.setChecked(self.auto_reconnect)
        a.toggled.connect(self.set_auto_reconnect)
        m.addAction(a)

    # ================================================================ connection
    def refresh_ports(self):
        cur = self.port_cb.currentText()
        self.port_cb.clear()
        self.port_cb.addItems(hexbus.list_ports())
        self.port_cb.setCurrentText(cur or hexbus.SIM_PORT)

    def toggle_connection(self):
        if self.link.connected:
            self.link.close()
            self._log.emit("INFO", tr("Connection closed"))
            self._update_controls()
            return
        port = self.port_cb.currentText()
        try:
            baud = int(self.baud_cb.currentText())
            if baud <= 0:
                raise ValueError
        except ValueError:
            return self.error(tr("Invalid baud rate"), self.baud_cb.currentText())
        self.conn_btn.setEnabled(False)
        self.conn_pill.set(tr("Connecting…"), "accent")

        def done(_):
            self._log.emit("INFO", tr("Connected to {0} @ {1}").format(port, baud))
            self._update_controls()

        def fail(exc):
            self._update_controls()
            self.error(tr("Could not connect"), exc)
        self.bus.run(lambda: self.link.open(port, baud), done, fail)

    def _update_controls(self):
        on = self.link.connected
        if on != self._was_connected:
            self._was_connected = on
            self.connection_changed.emit(on)
        self.conn_btn.setEnabled(self._exclusive is None)
        self.conn_btn.setText(tr("Disconnect") if on else tr("Connect"))
        self.conn_btn.setProperty("variant", "danger" if on else "primary")
        theme.repolish(self.conn_btn)
        ui.refresh_icons(self.conn_btn.parentWidget())
        if on:
            self.conn_btn.setIcon(icons.icon("plug", "danger", 16))
        self.port_cb.setEnabled(not on)
        self.baud_cb.setEnabled(not on)
        self.refresh_btn.setEnabled(not on)
        if on and self._board == "closed":
            self.cstats["since"] = time.time()
            self._port_lost = None
            self.reconnect_timer.stop()
            self._lost = None
            self.board_id, self._id_checked = None, False
            self.reset_counters()
            self._set_board("checking")
            self.health_timer.start()
            self._ping()
        elif not on and self._board != "closed":
            self.health_timer.stop()
            self._set_board("closed")
        reg = self.reg
        free = on and self._exclusive is None
        ip = self._block_ip()
        self.read_all_btn.setEnabled(bool(free and ip and any(r.readable for r in ip.registers)))
        self.read_btn.setEnabled(bool(free and reg and reg.readable))
        self.write_btn.setEnabled(bool(free and reg and reg.writable))
        self._update_panel_btn()
        self.value_ed.setEnabled(bool(reg and reg.writable))
        self.reset_btn.setEnabled(bool(reg and reg.writable))
        self.watch_btn.setEnabled(bool(reg and reg.readable and not reg.read_changes))
        self.cfg_btn.setEnabled(bool(reg and reg.writable))
        self.cfg_btn.setText(tr("Update config row") if self.cfg_edit is not None else tr("Add to config"))
        self._update_watch_controls()
        self._update_config_controls()
        for row in range(self.fields.rowCount()):
            holder = self.fields.cellWidget(row, F_WRITE)
            for b in (holder.findChildren(type(self.write_btn)) if holder else []):
                if b.property("command"):
                    b.setEnabled(free)

    # ================================================================ address map
    def _extra(self):
        """IPs added in the debugger only (stored in the project under "debug")."""
        d = self.ctx.project.debug or {}
        return [IPBlock.from_dict(x) for x in d.get("extra_ips", [])]

    def _set_extra(self, ips):
        d = dict(self.ctx.project.debug or {})
        if ips:
            d["extra_ips"] = [ip.to_dict() for ip in ips]
        else:
            d.pop("extra_ips", None)
        self.ctx.project.debug = d or None
        self.ctx.mark_modified(self.tool_id)

    def _find_ip(self, group, name):
        if group == "raw":
            return self.raw
        ips = self.ctx.address_ips() if group == "project" else self._extra()
        return next((ip for ip in ips if ip.name == name), None)

    def _fill_tree(self):
        """The blocks: subsystems and IPs as the address map nests them, then the extra IPs. Their
        registers are listed beside it (_fill_regs)."""
        sel_reg = self._sel_key()
        sel_block = self._block
        self.tree.blockSignals(True)
        self.tree.clear()
        mono = theme.mono_font()
        muted = theme.manager().color("muted")
        tok = theme.manager().tokens
        self._addr_index = []
        n_blocks = n_regs = 0
        target = None

        def group_item(title):
            g = QTreeWidgetItem([title, "", ""])
            f = g.font(0)
            f.setBold(True)
            g.setFont(0, f)
            g.setForeground(0, muted)
            g.setFlags(Qt.ItemFlag.ItemIsEnabled)
            self.tree.addTopLevelItem(g)
            return g

        def ip_item(ip, group, path):
            nonlocal target, n_blocks, n_regs
            n_blocks += 1
            n_regs += len(ip.registers)
            it = QTreeWidgetItem([ip.name, hex32(ip.base), str(len(ip.registers))])
            it.setData(0, CHIP, block_tag("IP" if group == "project" else "EXT", tok))
            bold = it.font(0)
            bold.setWeight(QFont.Weight.DemiBold)
            it.setFont(0, bold)
            it.setFont(1, mono)
            it.setFont(2, mono)
            it.setForeground(1, muted)
            it.setTextAlignment(2, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            it.setToolTip(0, single_line(ip.desc))
            it.setData(0, ROLE, (group, ip.name, None))
            it.setData(1, ROLE, path)
            if ip.panel:
                info = self.ifaces.get(ip.panel)
                it.setIcon(2, icons.icon("external", "accent" if info else "muted", 12))
                it.setToolTip(0, single_line(ip.desc) + "\n" + (
                    tr("{0}: double-click to open").format(info.label(language())) if info
                    else tr("IP interface: {0} (not found)").format(ip.panel)))
                pair = ((self.ctx.project.debug or {}).get("interfaces", {}).get(ip.name, {}) or {}).get("pair")
                if pair and pair.get("peer"):
                    it.setToolTip(0, it.toolTip(0) + "\n" + tr("4-wire pair with {0} ({1})").format(
                        pair["peer"], "TX" if pair.get("role") == "tx" else "RX"))
            if sel_block == (group, ip.name):
                target = it
            return it

        proj = self.ctx.project
        ips = self.ctx.address_ips()
        g = group_item(tr("PROJECT"))
        if not ips:
            e = QTreeWidgetItem([tr("Address map is empty (System Builder)"), "", ""])
            e.setForeground(0, muted)
            e.setFlags(Qt.ItemFlag.ItemIsEnabled)
            g.addChild(e)
        by_name = {ip.name: ip for ip in ips}

        def level(items, parent_item, path):
            for inst in sorted(items, key=lambda i: i.base):
                here = path + [inst.name]
                window = addrmap.window_of(proj, inst)
                if inst.bridge and inst.sequencer and inst.name in by_name:
                    # a command sequencer: a block with its own registers, its slaves under it
                    node = ip_item(by_name[inst.name], "project", here)
                    node.setData(0, CHIP, block_tag("SEQ", tok))
                    parent_item.addChild(node)
                    self._addr_index.append((inst.base, inst.base + max(4, inst.self_window or 4),
                                             "project", by_name[inst.name], here))
                    level(inst.children, node, here)
                elif inst.bridge:
                    node = QTreeWidgetItem([inst.name, hex32(inst.base), ""])
                    node.setFont(1, mono)
                    node.setForeground(1, muted)
                    node.setData(0, CHIP, block_tag("SUB", tok))
                    bold = node.font(0)
                    bold.setWeight(QFont.Weight.DemiBold)
                    node.setFont(0, bold)
                    node.setData(0, ROLE, ("bridge", inst.name, None))
                    node.setData(1, ROLE, here)
                    node.setToolTip(0, tr("Subsystem: the IPs grouped in it (addresses are global)"))
                    parent_item.addChild(node)
                    if sel_block == ("bridge", inst.name):
                        nonlocal_target(node)
                    level(inst.children, node, here)
                elif inst.name in by_name:
                    parent_item.addChild(ip_item(by_name[inst.name], "project", here))
                    self._addr_index.append((inst.base, inst.base + max(4, window), "project", by_name[inst.name], here))

        def nonlocal_target(node):
            nonlocal target
            target = node
        level(proj.instances, g, [])
        extra = self._extra()
        if extra:
            g = group_item(tr("EXTRA IPS"))
            for ip in sorted(extra, key=lambda i: i.base):
                g.addChild(ip_item(ip, "extra", [ip.name]))
                self._addr_index.append((ip.base, ip.base + max(4, ip.span), "extra", ip, [ip.name]))
        # the most specific block first (a sequencer's slaves before the sequencer)
        self._addr_index.sort(key=lambda e: e[1] - e[0])
        self.blocks_info.setText(tr("{0} blocks · {1} regs").format(n_blocks, n_regs))
        self.tree.expandAll()
        self.tree.blockSignals(False)
        self._search_index = None
        if target is not None:
            self.tree.setCurrentItem(target)
            self._select_block(target)
        elif sel_block and sel_block[0] == "raw":
            self._fill_regs()
        else:
            self._block = None
            self._fill_regs()
        if sel_reg:
            it = self._reg_item(sel_reg)
            if it is not None:
                self.regs.setCurrentItem(it)
                return
        if self.reg is not None and self.group != "raw":
            self.regs.setCurrentItem(None)
            self._select(None)

    def _sel_key(self):
        it = self.regs.currentItem() if hasattr(self, "regs") else None
        return it.data(0, ROLE) if it else None

    def _block_ip(self):
        if not self._block or self._block[0] == "bridge":
            return None
        return self._find_ip(*self._block)

    def _select_block(self, item, _prev=None):
        key = item.data(0, ROLE) if item else None
        block = (key[0], key[1]) if key else None
        if block == self._block and self.regs.topLevelItemCount():
            return
        self._block = block
        self._fill_regs()
        if self.reg is not None and (self.group, self.ip.name if self.ip else None) != block:
            self.regs.setCurrentItem(None)
            self._select(None)
        self._update_panel_btn()

    def _fill_regs(self):
        """The registers of the selected block, with the last value read on any screen."""
        self.regs.blockSignals(True)
        self.regs.clear()
        mono = theme.mono_font()
        block, ip = self._block, None
        path = []
        it = self.tree.currentItem()
        if it is not None and it.data(1, ROLE):
            path = list(it.data(1, ROLE))
        if block and block[0] == "raw":
            ip = self.raw
            self.crumb.setText(tr("RAW ACCESS"))
            self.block_title.setText(tr("Raw address access"))
            self.block_sub.setText(tr("any address that has no register map"))
            r = QTreeWidgetItem([tr("Raw address"), hex32(ip.base), "RW", "", ""])
            r.setData(0, ROLE, ("raw", hex32(ip.base), "DATA"))
            r.setFont(1, mono)
            self.regs.addTopLevelItem(r)
        elif block and block[0] == "bridge":
            inst = self.ctx.project.get_instance(block[1])
            self.crumb.setText(" › ".join([tr("PROJECT")] + path[:-1]))
            self.block_title.setText(block[1])
            n = len(inst.children) if inst else 0
            self.block_sub.setText(tr("subsystem · {0} · {1} blocks").format(hex32(inst.base) if inst else "", n))
        elif block:
            ip = self._find_ip(*block)
            if ip is not None:
                top = tr("PROJECT") if block[0] == "project" else tr("EXTRA IPS")
                self.crumb.setText(" › ".join([top] + path[:-1]))
                self.block_title.setText(ip.name)
                end = self._block_end(block[0], ip)
                kind = ip.ref or ip.source or ""
                self.block_sub.setText("  ·  ".join(x for x in (kind, f"{hex32(ip.base)}–{hex32(end - 1)}",
                                                                 tr("{0} regs").format(len(ip.registers))) if x))
                tok = theme.manager().tokens
                acc_font = _scaled(self.regs.font(), 0.85)
                acc_font.setBold(True)
                for reg in ip.registers:
                    r = QTreeWidgetItem([reg.name, f"0x{reg.offset:03X}", reg.access, hex32(reg.reset), "", ""])
                    r.setData(0, ROLE, (block[0], ip.name, reg.name))
                    for c in (1, 3, 4):
                        r.setFont(c, mono)
                    r.setForeground(1, QColor(tok["muted"]))
                    r.setForeground(3, QColor(tok["muted"]))
                    r.setFont(2, acc_font)
                    r.setForeground(2, QColor(acc_color(reg.access, tok)))
                    r.setTextAlignment(5, Qt.AlignmentFlag.AlignCenter)
                    r.setToolTip(0, single_line(reg.desc))
                    self.regs.addTopLevelItem(r)
        if ip is None and not (block and block[0] == "bridge"):
            self.crumb.setText("")
            self.block_title.setText(tr("Select a block"))
            self.block_sub.setText("")
        self.regs.blockSignals(False)
        self.read_all_btn.setEnabled(bool(ip and self.link.connected and self._exclusive is None
                                          and any(r.readable for r in ip.registers)))
        self._update_reg_values()
        self._filter_regs()

    def _block_end(self, group, ip):
        for lo, hi, g, other, _p in self._addr_index:
            if g == group and other.name == ip.name and lo == ip.base:
                return hi
        return ip.base + max(4, ip.span)

    def _update_reg_values(self):
        """Value column of the register list: the last value read (any screen); a value that
        changed since the read before it in the highlight colour; a dot for the watched ones."""
        tok = theme.manager().tokens
        mono = theme.mono_font()
        bold = theme.mono_font()
        bold.setBold(True)
        watched = {tuple(w["key"]) for w in self.watch}
        for i in range(self.regs.topLevelItemCount()):
            it = self.regs.topLevelItem(i)
            key = it.data(0, ROLE)
            ip, reg = self._resolve(key) if key else (None, None)
            if reg is None:
                continue
            addr = ip.address(reg)
            got = self.reads.get(addr) if reg.readable else None
            text = hex32(got[0]) if got else ("" if reg.readable else "—")
            changed = bool(got) and addr in self.prev_reads and self.prev_reads[addr] != got[0]
            if it.text(4) != text:
                it.setText(4, text)
                if got:
                    tip = tr("Read {0} · {1}").format(got[1], got[2])
                    if changed:
                        tip += "\n" + tr("before: {0}").format(hex32(self.prev_reads[addr]))
                    it.setToolTip(4, tip)
            it.setFont(4, bold if changed else mono)
            it.setForeground(4, QColor(tok["changed"] if changed else tok["text"]))
            dot = "●" if tuple(key) in watched else ""
            if it.text(5) != dot:
                it.setText(5, dot)
                it.setForeground(5, QColor(tok["watch_dot"]))

    def _filter_regs(self, *_):
        q = self.reg_filter.text().strip().lower()
        for i in range(self.regs.topLevelItemCount()):
            it = self.regs.topLevelItem(i)
            if not q:
                it.setHidden(False)
                continue
            ip, reg = self._resolve(it.data(0, ROLE))
            words = [reg.name, reg.desc] + [f.name for f in reg.fields] if reg else [it.text(0)]
            it.setHidden(not any(q in (w or "").lower() for w in words))

    def _reg_item(self, key):
        for i in range(self.regs.topLevelItemCount()):
            it = self.regs.topLevelItem(i)
            data = it.data(0, ROLE)
            if data is not None and tuple(data) == tuple(key):
                return it
        return None

    def _select(self, item, _prev=None):
        key = item.data(0, ROLE) if item else None
        if not key or key[2] is None:
            self.ip = self.reg = None
            self.group = None
        elif key[0] == "raw":
            self.group = "raw"
            self.ip, self.reg = self.raw, self.raw.registers[0]
        else:
            self.group = key[0]
            self.ip = self._find_ip(key[0], key[1])
            self.reg = self.ip.get_register(key[2]) if self.ip else None
        if self.cfg_edit is not None:          # leaving the config row being edited
            if self.cfg_edit >= len(self.config) or not key or tuple(key) != tuple(self.config[self.cfg_edit]["key"]):
                self.cfg_edit = None
        self.read_value = None
        self.staged = None
        self._show_register()
        self._update_panel_btn()

    def select_key(self, key):
        """Show a block (key[2] None) or a register: (group, ip, register)."""
        if key[0] == "raw":
            self.open_raw(parse_int(key[1]) if key[1] else None)
            return self._reg_item(("raw", hex32(self.raw.base), "DATA"))
        blk = self._find_item((key[0], key[1], None))
        if blk is None:
            return None
        if self.tree.currentItem() is not blk:
            self.tree.setCurrentItem(blk)
        self.tree.scrollToItem(blk)
        if key[2] is None:
            return blk
        it = self._reg_item(key)
        if it is not None:
            self.regs.setCurrentItem(it)
            self.regs.scrollToItem(it)
        return it

    def open_raw(self, addr=None):
        """Raw address access: any address, with no register map."""
        if addr is not None:
            self.raw = raw_ip(addr & 0xFFFFFFFC)
            self.raw_ed.setText(hex32(self.raw.base))
        self.tree.blockSignals(True)
        self.tree.setCurrentItem(None)
        self.tree.clearSelection()
        self.tree.blockSignals(False)
        self._block = ("raw", "")
        self._fill_regs()
        self._update_panel_btn()
        self.regs.setCurrentItem(self.regs.topLevelItem(0))
        self.raw_ed.setFocus()

    def on_project_replaced(self):
        self.refresh_interfaces()          # the project's libraries may hold other interfaces
        self.on_project_modified()

    def on_project_modified(self):
        self._fill_tree()
        self._fill_watch(rebuild=True)
        self._fill_config(rebuild=True)

    # ---------------------------------------------------------------- extra IPs
    def add_from_spec(self):
        path, _ = QFileDialog.getOpenFileName(self, tr("Register spec"), ROOT,
                                              tr("Register spec (*.regspec.json);;JSON (*.json)"))
        if not path:
            return
        try:
            spec = G.ModuleSpec.load(path)
        except Exception as exc:  # noqa: BLE001
            return self.error(tr("Could not open"), exc)
        w = 0x1000
        while w < spec.span:
            w <<= 1
        base = BaseDialog.ask(self, tr("{0}: base address").format(spec.module), 0x00000000, w,
                              tr("The IP's address on the hardware."))
        if base is None:
            return
        self._add_extra([G.to_ipblock(spec, base)])

    def add_from_project(self):
        path, _ = QFileDialog.getOpenFileName(self, tr("Project file"), ROOT, tr("AXIL project (*.axproj.json);;JSON (*.json)"))
        if not path:
            return
        try:
            proj = Project.load(path)
        except Exception as exc:  # noqa: BLE001
            return self.error(tr("Could not open"), exc)
        placed = proj.address_ips()
        if not placed:
            QMessageBox.information(self, self.title, tr("The address map of this project file has no IPs."))
            return
        names = [f"{ip.name}  ({hex32(ip.base)})" for ip in placed]
        choice, ok = QInputDialog.getItem(self, tr("Add IP"), tr("IP to add:"), [tr("All")] + names, 0, False)
        if not ok:
            return
        ips = placed if choice == tr("All") else [placed[names.index(choice)]]
        out = []
        for ip in ips:
            ip = copy.deepcopy(ip)
            ip.ref = ""
            out.append(ip)
        self._add_extra(out)

    def add_from_library(self):
        items = [(lib, e) for lib in self.ctx.libraries for e in lib.entries]
        if not items:
            QMessageBox.information(self, self.title, tr("No open IP library, or no IP in the libraries (IP Library)."))
            return
        labels = [f"{lib.name} / {e.name} ({e.version})" for lib, e in items]
        choice, ok = QInputDialog.getItem(self, tr("Add IP from a library"), "IP:", labels, 0, False)
        if not ok:
            return
        lib, e = items[labels.index(choice)]
        w = 0x1000
        span = max((r.offset for r in e.ip.registers), default=0) + 4
        while w < span:
            w <<= 1
        base = BaseDialog.ask(self, tr("{0}: base address").format(e.name), 0x00000000, w, tr("The IP's address on the hardware."))
        if base is None:
            return
        ip = e.definition()
        ip.base, ip.regspec, ip.source = base, None, lib.name
        self._add_extra([ip])

    def _add_extra(self, new):
        taken = {i.name for i in self.ctx.project.all_instances()}
        clash = [ip.name for ip in new if ip.name in taken]
        if clash:
            QMessageBox.warning(self, self.title, tr("The project already has IPs with these names: {0}. They were not added.").format(', '.join(clash)))
        new = [ip for ip in new if ip.name not in taken]
        if not new:
            return
        keep = [ip for ip in self._extra() if ip.name not in {n.name for n in new}]
        self._set_extra(keep + new)
        self._fill_tree()
        self.status(tr("{0} IPs added").format(len(new)))

    def remove_extra(self):
        blk = self._block
        if not blk or blk[0] != "extra":
            return
        self._set_extra([ip for ip in self._extra() if ip.name != blk[1]])
        self._block = None
        self._fill_tree()

    def _raw_addr_changed(self):
        try:
            raw_a = parse_int(self.raw_ed.text())
            if not 0 <= raw_a <= 0xFFFFFFFF:
                raise ValueError("out of range")
            a = raw_a & 0xFFFFFFFC
        except ValueError:
            self.raw_ed.setStyleSheet(f"border-color: {theme.manager().tokens['danger']};")
            return
        self.raw_ed.setStyleSheet("")
        self.raw_ed.setText(hex32(a))
        self.raw = raw_ip(a)
        self.ip, self.reg, self.group = self.raw, self.raw.registers[0], "raw"
        self.read_value = self.staged = None
        if self._block and self._block[0] == "raw":
            it = self.regs.topLevelItem(0)
            if it is not None:
                it.setText(1, hex32(a))
                it.setData(0, ROLE, ("raw", hex32(a), "DATA"))
            self._update_reg_values()
        self._show_register()

    # ================================================================ register panel
    def _show_register(self):
        reg = self.reg
        is_raw = self.ip is self.raw and reg is not None
        self.raw_row.setVisible(is_raw)
        if not reg:
            self.reg_title.setText(tr("Select a register"))
            self.reg_addr.setText("")
            self.reg_desc.setText(tr("Select a register in the map on the left."))
            self.access_pill.hide()
            self.reset_lbl.setText("—")
            self.diff_lbl.setText("—")
            self.bits.set(None, None, None)
            self.fields.setRowCount(0)
            self.value_ed.clear()
            self.read_lbl.setText("—")
            self.stamp.clear()
        else:
            addr = self.ip.address(reg)
            self.reg_title.setText(tr("Raw address access") if is_raw else f"{self.ip.name}.{reg.name}")
            self.reg_addr.setText(hex32(addr))
            self.reg_desc.setText(reg.desc or tr("No description"))
            c = acc_color(reg.access)
            self.access_pill.setText(reg.access)
            self.access_pill.setStyleSheet(f"color: {c}; border: 1px solid {c}; border-radius: 3px; "
                                           "padding: 0 5px; font-size: 10px; font-weight: 700; background: transparent;")
            self.access_pill.show()
            self.reset_lbl.setText(hex32(reg.reset))
            cached = self.reads.get(addr) if reg.readable else None
            if self.read_value is None and cached:
                self.read_value = cached[0]
            if self.staged is None:
                self.staged = self._base_value()
            self.read_lbl.setText(hex32(self.read_value) if self.read_value is not None else "—")
            self.value_ed.setText(hex32(self.staged))
            if cached:
                self.stamp.setText(tr("Read {0} · {1}").format(cached[1], cached[2]))
            elif self.read_value is None:
                self.stamp.setText(tr("Not read yet") if reg.readable else tr("Write-only register: cannot be read"))
            self._fill_fields()
        self._update_controls()

    def _base_value(self):
        """Starting point of a write: what was read (PULSE and W1C bits cleared, so they are not
        re-triggered); for write-only registers the last written value, else the reset value."""
        reg = self.reg
        clear = reg.mask_of("PULSE", "W1C")
        if reg.readable and self.read_value is not None:
            return self.read_value & ~clear & 0xFFFFFFFF
        return self.last_written.get(self.ip.address(reg), reg.reset) & ~clear & 0xFFFFFFFF

    def _fmt(self, f):
        return self.view_cb.currentData() or f.fmt

    def _fill_fields(self):
        reg = self.reg
        if reg is None:
            return
        self._loading = True
        t = theme.manager().tokens
        mono = theme.mono_font()
        muted = QColor(t["muted"])
        fields = sorted(reg.fields, key=lambda f: -f.lsb)
        self.fields.setRowCount(len(fields))
        for row, f in enumerate(fields):
            fmt = self._fmt(f)
            rv = f.extract(self.read_value) if self.read_value is not None else None
            sv = f.extract(self.staged) if self.staged is not None else 0
            meaning = f.read_meaning(rv) if rv is not None else ""
            cells = [f.name, f.bits, f.kind or reg.access, N.label(fmt, f.width),
                     "" if rv is None else N.format_value(rv, f.width, fmt, f.meanings()),
                     None, meaning or single_line(f.desc)]
            for col, text in enumerate(cells):
                if text is None:
                    continue
                it = QTableWidgetItem(text)
                it.setFlags(Qt.ItemFlag.ItemIsEnabled)
                if col in (F_BITS, F_READ):
                    it.setFont(mono)
                if col == F_TYPE or (col == F_MEAN and not meaning):
                    it.setForeground(muted)
                if col == F_KIND:
                    it.setForeground(QColor(acc_color(text, t)))
                    kf = it.font()
                    kf.setBold(True)
                    it.setFont(kf)
                if col == F_READ and rv is not None:
                    fbase, ffrac = N.split(f.fmt, f.width)
                    it.setToolTip("\n".join(f"{a}: {b}" for a, b in
                                            N.all_views(rv, f.width, ffrac, signed_fix=(fbase == "sfix"))))
                else:
                    it.setToolTip(f.desc)
                self.fields.setItem(row, col, it)
            holder = self._editor(f, fmt, sv)
            holder.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
            self.fields.setCellWidget(row, F_WRITE, holder)
        self.fields.resizeColumnsToContents()
        hdr = self.fields.horizontalHeader()
        hdr.setSectionResizeMode(F_MEAN, QHeaderView.ResizeMode.Stretch)
        self.fields.setColumnWidth(F_WRITE, max(self.fields.columnWidth(F_WRITE), 210))
        self._loading = False
        self._update_summary()
        self._update_controls()

    def _update_summary(self):
        """Diff box, bit grid and the highlight of the bit fields that the write changes."""
        reg = self.reg
        if reg is None:
            return
        read, staged = self.read_value, self.staged
        diff = (read ^ staged) & 0xFFFFFFFF if (read is not None and staged is not None and reg.writable) else 0
        self.diff_lbl.setText(hex32(diff) if diff else "—")
        self.bits.set(reg, read, staged if reg.writable else read)
        for row in range(self.fields.rowCount()):
            item, holder = self.fields.item(row, F_NAME), self.fields.cellWidget(row, F_WRITE)
            f = reg.get_field(item.text()) if item else None
            if f is None or holder is None:
                continue
            on = "true" if diff and f.extract(diff) else ""
            if (holder.property("changed") or "") != on:
                holder.setProperty("changed", on)
                theme.repolish(holder)
                for w in holder.findChildren(QWidget):
                    theme.repolish(w)

    # ---------------------------------------------------------------- typed editors
    def _editor(self, f, fmt, value):
        """Typed input + a "⋯" menu (custom value in any type, register map edits)."""
        holder = self._typed_editor(f, fmt, value)
        more = QToolButton()
        more.setText("⋯")
        more.setProperty("variant", "ghost")
        more.setToolTip(tr("Write a custom value · edit the register map"))
        more.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        more.setMenu(self._field_menu(f))
        holder.layout().addWidget(more)
        return holder

    def _field_menu(self, f):
        m = QMenu(self)
        reg = self.reg
        kind = f.kind or reg.access
        if reg.writable and kind not in ("RO", "CONST"):
            m.addAction(tr("Write a custom value…"), lambda: self.custom_value(f))
        if self.group == "project" and self.ip.ref:
            m.addAction(tr("Edit in the Register Map Editor…"),
                        lambda: self.edit_register_map(self.ip.ref, self.reg.name, f.name))
        elif self.group == "extra":
            m.addAction(tr("Data type and value meanings (this extra IP only)…"), lambda: self.edit_field_map(f))
        if m.isEmpty():
            a = m.addAction(tr("No action for this bit field"))
            a.setEnabled(False)
        return m

    def _field_menu_at(self, pos):
        row = self.fields.rowAt(pos.y())
        if row < 0 or self.reg is None:
            return
        name = self.fields.item(row, F_NAME).text()
        f = self.reg.get_field(name)
        if f:
            self._field_menu(f).exec(self.fields.viewport().mapToGlobal(pos))

    def _typed_editor(self, f, fmt, value):
        """Input widget for one bit field, chosen by its kind and data type:
        RO / CONST: none · PULSE: send button · W1C: clear button · defined write values: list ·
        bool (or 1 bit): switch · anything else: a number box in the field's own format."""
        reg = self.reg
        kind = f.kind or reg.access
        base, _ = N.split(fmt, f.width)
        holder = QWidget()
        lay = QHBoxLayout(holder)
        lay.setContentsMargins(4, 2, 4, 2)
        lay.setSpacing(6)
        if not reg.writable or kind in ("RO", "CONST"):
            lay.addWidget(ui.label(tr("read-only"), "muted"))
            lay.addStretch(1)
            return holder
        if kind == "PULSE":
            if f.width == 1:
                b = ui.button(tr("Send pulse"), "play", None, lambda: self.command(f, 1), tr("writes 1 to {0}").format(f.name))
            else:
                ed = self._number_edit(f, fmt, 1, stage=False)
                lay.addWidget(ed, 1)
                b = ui.button(tr("Send"), "play", None, lambda: self._command_from(ed, f, fmt), tr("Send with this value"))
            b.setProperty("command", True)
            lay.addWidget(b)
            return holder
        if kind == "W1C":
            b = ui.button(tr("Clear"), None, None, lambda: self.command(f, (1 << f.width) - 1),
                          tr("Clears the {0} flags by writing 1").format(f.name))
            b.setProperty("command", True)
            lay.addWidget(b)
            lay.addStretch(1)
            return holder
        choices = f.write_choices()
        if choices:
            cb = QComboBox()
            vfmt = "hex" if base == "enum" else fmt
            for e in choices:
                cb.addItem(f"{e.write}  ({N.format_value(e.value, f.width, vfmt)})", e.value)
            if cb.findData(value) < 0:
                cb.addItem(tr("{0}  (undefined)").format(N.format_value(value, f.width, vfmt)), value)
            cb.setCurrentIndex(cb.findData(value))
            cb.currentIndexChanged.connect(lambda _i, cb=cb: self._stage(f, cb.currentData()))
            lay.addWidget(cb, 1)
            return holder
        if base == "bool" or (f.width == 1 and not f.fmt):
            sw = QCheckBox("true" if value else "false")
            sw.setChecked(bool(value))
            sw.toggled.connect(lambda on, sw=sw: (sw.setText("true" if on else "false"), self._stage(f, int(on))))
            lay.addWidget(sw)
            lay.addStretch(1)
            return holder
        lay.addWidget(self._number_edit(f, fmt, value), 1)
        return holder

    def _number_edit(self, f, fmt, value, stage=True):
        vfmt = "hex" if N.split(fmt, f.width)[0] == "enum" else fmt
        ed = QLineEdit(N.format_value(value, f.width, vfmt))
        ed.setProperty("mono", "true")
        ed.setToolTip(tr("{0}, {1} bits · 0x / 0b prefixes also work").format(N.LABELS.get(N.split(vfmt, f.width)[0], vfmt), f.width))
        if stage:
            ed.textEdited.connect(lambda _t, ed=ed: self._typed(ed, f, vfmt))
        return ed

    def _typed(self, ed, f, fmt):
        try:
            v = N.parse_value(ed.text(), f.width, fmt, f.meanings())
        except ValueError as exc:
            ed.setStyleSheet(f"border-color: {theme.manager().tokens['danger']};")
            ed.setToolTip(str(exc))
            return
        ed.setStyleSheet("")
        self._stage(f, v)

    def _stage(self, f, v):
        if self._loading or self.staged is None:
            return
        self.staged = f.insert(self.staged, v) & 0xFFFFFFFF
        self.value_ed.setText(hex32(self.staged))
        self._update_summary()

    def _value_edited(self, text):
        try:
            self.staged = parse_int(text) & 0xFFFFFFFF
        except ValueError:
            return
        self._fill_fields()

    def _reset_staged(self):
        if self.reg is None:
            return
        self.staged = self._base_value()
        self.value_ed.setText(hex32(self.staged))
        self._fill_fields()

    # ================================================================ bus access
    def read_reg(self):
        ip, reg = self.ip, self.reg
        if not (self.link.connected and self._exclusive is None and reg and reg.readable):
            return
        addr = ip.address(reg)
        if self._locked_out([addr]):
            return

        def ok(value):
            if self.reg is reg:
                self.read_value = value
                self.staged = self._base_value()
                self.value_ed.setText(hex32(self.staged))
                self._fill_fields()
            self._record(addr, value, tr("register panel"))
        self.bus.run(self._as(tr("Register panel"), lambda: self.link.read(addr)), ok,
                     lambda e: self.error(tr("Read error"), e))

    # ---------------------------------------------------------------- shared read cache
    def _record(self, addr, value, source):
        """A value was read from the board (panel, live watch, config): remember it with the time
        and show it on every screen that displays this address."""
        now = time.time()
        ts = time.strftime("%H:%M:%S", time.localtime(now))
        if addr in self.reads:
            self.prev_reads[addr] = self.reads[addr][0]
        self.reads[addr] = (value, ts, source)
        # register panel
        if self.reg is not None and self.reg.readable and self.ip.address(self.reg) == addr:
            old_base = self._base_value()
            changed = value != self.read_value
            self.read_value = value
            self.read_lbl.setText(hex32(value))
            self.stamp.setText(tr("Read {0} · {1}").format(ts, source))
            editing = self.value_ed.hasFocus() or self.fields.isAncestorOf(QApplication.focusWidget() or self)
            if self.staged == old_base and not editing:
                self.staged = self._base_value()
                self.value_ed.setText(hex32(self.staged))
                if changed:
                    self._fill_fields()
            elif changed:
                self._update_read_cells()
            self._update_summary()
        # live watch rows of the same address
        for w in self.watch:
            ip, reg = self._resolve(w["key"])
            if reg is not None and ip.address(reg) == addr:
                w["flash"] = w["value"] is not None and value != w["value"]
                if value != w["value"]:
                    w["changed"] = ts if w["value"] is not None else "—"
                w["value"] = value
                w["read"] = ts
                w["history"].append((now, value))
        self._fill_watch()
        self._schedule_history()
        self._fill_config()
        self._regs_timer.start()

    def _update_read_cells(self):
        """Refresh the "Okunan" and meaning cells without rebuilding the editors."""
        reg = self.reg
        if reg is None or self.read_value is None:
            return
        for row in range(self.fields.rowCount()):
            f = reg.get_field(self.fields.item(row, F_NAME).text())
            if f is None:
                continue
            rv = f.extract(self.read_value)
            fmt = self._fmt(f)
            self.fields.item(row, F_READ).setText(N.format_value(rv, f.width, fmt, f.meanings()))
            meaning = f.read_meaning(rv)
            self.fields.item(row, F_MEAN).setText(meaning or single_line(f.desc))

    def _write(self, value, what):
        ip, reg = self.ip, self.reg
        if not (self.link.connected and self._exclusive is None and reg and reg.writable):
            return
        addr = ip.address(reg)
        if self._locked_out([addr]) or not self._guard_ok([addr]):
            return

        def ok(_):
            self.last_written[addr] = value
            if self.reg is reg:
                self.stamp.setText(f"{what} {time.strftime('%H:%M:%S')} · {hex32(value)}")
                if reg.readable:
                    self.read_reg()
                else:
                    self.staged = self._base_value()
                    self.value_ed.setText(hex32(self.staged))
                    self._fill_fields()
        self.bus.run(self._as(tr("Register panel"), lambda: self.link.write(addr, value)), ok,
                     lambda e: self.error(tr("Write error"), e))

    def write_reg(self):
        if self.reg is None or not self.reg.writable:
            return
        try:
            value = parse_int(self.value_ed.text())
            if not 0 <= value <= 0xFFFFFFFF:
                raise ValueError("out of range")
        except ValueError:
            return self.error(tr("Invalid value"), self.value_ed.text())
        self._write(value, tr("Written"))

    def command(self, f, v):
        """PULSE / W1C: write this field right away. Other fields keep their values; other PULSE
        and W1C bits are written 0 so they do not fire."""
        base = self._base_value()
        self._write(f.insert(base, v) & 0xFFFFFFFF, tr("{0} sent").format(f.name))

    def _command_from(self, ed, f, fmt):
        try:
            v = N.parse_value(ed.text(), f.width, fmt, f.meanings())
        except ValueError as exc:
            return self.status(f"{f.name}: {exc}")
        self.command(f, v)

    # ================================================================ custom value / map edits
    def custom_value(self, f):
        reg = self.reg
        kind = f.kind or reg.access
        command = kind in ("PULSE", "W1C")
        cur = f.extract(self.staged) if self.staged is not None else 0
        res = CustomValueDialog.ask(self, f, cur, KIND_READS.get(f.kind, reg.readable),
                                    KIND_WRITES.get(f.kind, reg.writable), command,
                                    can_keep=self.group == "extra")
        if res is None:
            return
        if res["meaning"] is not None:
            f.values = [e for e in f.values if e.value != res["meaning"].value] + [res["meaning"]]
            f.values.sort(key=lambda e: e.value)
            self._save_ip()
        if res["now"]:
            self.command(f, res["value"])
        else:
            self.staged = f.insert(self.staged, res["value"]) & 0xFFFFFFFF
            self.value_ed.setText(hex32(self.staged))
            self._fill_fields()

    def edit_field_map(self, f):
        res = FieldMapDialog.ask(self, f, f.kind)
        if res is None:
            return
        f.fmt, f.values = res["fmt"], res["values"]
        self._save_ip()
        self._fill_fields()

    def _save_ip(self):
        """Persist an edit of a debug-only (extra) IP; project IPs are edited in the Register Map Editor."""
        if self.group == "extra":
            self._set_extra([self.ip if x.name == self.ip.name else x for x in self._extra()])
            self.status(tr("Register map updated"))

    # ================================================================ IP interfaces
    def find_ip(self, group, name):
        return self._find_ip(group, name)

    def record(self, addr, value, source):
        self._record(addr, value, source)

    def record_many(self, reads, writes=(), source=""):
        """Batch-record reads and writes from an IP interface into the Debug Bridge
        cache (reads, last_written, active Register panel, Live Watch) with a single
        UI refresh."""
        if not reads and not writes:
            return
        now = time.time()
        ts = time.strftime("%H:%M:%S", time.localtime(now))
        for addr, value in writes:
            self.last_written[addr] = value
        for addr, value in reads:
            self.reads[addr] = (value, ts, source)

        # Update active register panel if its address was touched
        if self.reg is not None and self.ip is not None:
            reg_addr = self.ip.address(self.reg)
            read_val = None
            for addr, value in reads:
                if addr == reg_addr:
                    read_val = value
            write_val = None
            for addr, value in writes:
                if addr == reg_addr:
                    write_val = value
            if read_val is not None and self.reg.readable:
                old_base = self._base_value()
                changed = read_val != self.read_value
                self.read_value = read_val
                self.read_lbl.setText(hex32(read_val))
                self.stamp.setText(tr("Read {0} · {1}").format(ts, source))
                editing = self.value_ed.hasFocus() or self.fields.isAncestorOf(QApplication.focusWidget() or self)
                if self.staged == old_base and not editing:
                    self.staged = self._base_value()
                    self.value_ed.setText(hex32(self.staged))
                    if changed:
                        self._fill_fields()
                elif changed:
                    self._update_read_cells()
            elif write_val is not None and not self.reg.readable:
                editing = self.value_ed.hasFocus() or self.fields.isAncestorOf(QApplication.focusWidget() or self)
                self.stamp.setText(tr("Write {0} · {1}").format(ts, source))
                if not editing:
                    self.staged = self._base_value()
                    self.value_ed.setText(hex32(self.staged))
                    self._fill_fields()

        # Update live watch rows once for the batch
        if reads:
            read_map = dict(reads)
            watch_hit = False
            for w in self.watch:
                ip, reg = self._resolve(w["key"])
                if reg is not None:
                    a = ip.address(reg)
                    if a in read_map:
                        value = read_map[a]
                        w["flash"] = w["value"] is not None and value != w["value"]
                        if value != w["value"]:
                            w["changed"] = ts if w["value"] is not None else "—"
                        w["value"] = value
                        w["read"] = ts
                        w["history"].append((now, value))
                        watch_hit = True
            if watch_hit:
                self._fill_watch()
                self._schedule_history()
            self._fill_config()
            self._regs_timer.start()

    def port_name(self):
        return self.port_cb.currentText() if self.link.connected else ""

    def refresh_interfaces(self):
        """Look for the interface applications again (settings folders, libraries, built-in)."""
        self.ifaces, errors = ifhost.discover(self.ctx)
        for e in errors:
            self._log.emit("ERR", e)

    def interface_folders(self):
        if ifhost.folders_dialog(self, self.ctx):
            self.refresh_interfaces()
            self._fill_tree()
            self._update_panel_btn()

    def _update_panel_btn(self):
        ip = self._block_ip() if self._block and self._block[0] in ("project", "extra") else None
        pid = ip.panel if ip is not None else ""
        self.panel_btn.setVisible(bool(pid))
        if pid:
            info = self.ifaces.get(pid)
            self.panel_btn.setText(info.label(language()) if info else tr("IP interface"))
            self.panel_btn.setToolTip((info.description(language()) + "\n" + tr("It uses this connection.")) if info
                                      else tr("IP interface: {0} (not found)").format(pid))
        if hasattr(self, "remove_act"):
            self.remove_act.setEnabled(bool(self._block and self._block[0] == "extra"))

    def _tree_double_click(self, item, _col=0):
        key = item.data(0, ROLE) if item else None
        if key and key[2] is None and key[0] != "raw":
            ip = self._find_ip(key[0], key[1])
            if ip is not None and ip.panel:
                self.open_panel(key[0], key[1])

    def open_panel(self, group=None, name=None):
        """Start (or bring to the front) the IP interface application of an IP."""
        if group is None:
            ip = self._block_ip()
            if ip is None:
                return
            group, name = self._block[0], ip.name
        ip = self._find_ip(group, name)
        if ip is None or not ip.panel:
            return
        info = self.ifaces.get(ip.panel)
        if info is None:
            self.refresh_interfaces()
            info = self.ifaces.get(ip.panel)
        if info is None:
            box = QMessageBox(self)
            box.setIcon(QMessageBox.Icon.Warning)
            box.setWindowTitle(tr("IP interface"))
            box.setText(tr("The interface '{0}' of {1} was not found.").format(ip.panel, name))
            box.setInformativeText(tr("Add the folder that holds it (with its axil-interface.json) to the IP interface folders."))
            folders = box.addButton(tr("IP interface folders…"), QMessageBox.ButtonRole.ActionRole)
            box.addButton(QMessageBox.StandardButton.Close)
            box.exec()
            if box.clickedButton() is folders:
                self.interface_folders()
            return None
        if info.protocol != ifc.PROTOCOL:
            self.error(tr("IP interface"), tr("{0} uses protocol {1}; this AXIL Studio speaks {2}.").format(
                info.label(language()), info.protocol, ifc.PROTOCOL))
            return None
        if self.service is None:
            self.service = ifhost.InterfaceService(self)
        try:
            return self.service.open(info, group, name)
        except RuntimeError as exc:
            self.error(tr("IP interface"), exc)
            return None

    def show_register(self, group, ip_name, reg_name=None):
        """Select a register (or the IP) in the tree and bring this window to the front."""
        if self.select_key((group, ip_name, reg_name)) is None:
            self.select_key((group, ip_name, None))
        self.rtabs.show_page(self.reg_card)
        win = self.window()
        win.showNormal()
        win.raise_()
        win.activateWindow()

    def _find_item(self, key):
        """The block item of (group, ip, None); for a register key, its block is selected and the
        register's row in the register list is returned."""
        if key[2] is not None:
            blk = self._find_item((key[0], key[1], None))
            if blk is None:
                return None
            if self.tree.currentItem() is not blk:
                self.tree.setCurrentItem(blk)
            return self._reg_item(key)
        stack = [self.tree.topLevelItem(i) for i in range(self.tree.topLevelItemCount())]
        while stack:
            it = stack.pop()
            data = it.data(0, ROLE)
            if data is not None and tuple(data) == tuple(key):
                return it
            stack += [it.child(i) for i in range(it.childCount())]
        return None

    def set_exclusive(self, owner):
        """An IP interface holds the whole link (None releases it): Connect, Read / Write and the
        config are locked meanwhile; the live watch pauses and goes on by itself afterwards."""
        self._exclusive = owner
        self._update_controls()
        self._update_watch_controls()
        self._update_config_controls()

    # ================================================================ link sharing
    def _locks_changed(self):
        lk = self.arbiter.link_holder(exclude=self)
        owner = lk.owner if lk is not None else None
        if (owner is None) != (self._exclusive is None):
            if owner is not None and self.poll_timer.isActive():
                self._log.emit("INFO", tr("Live watch paused: {0} holds the link").format(lk.label))
            elif owner is None and self.poll_timer.isActive():
                self._log.emit("INFO", tr("Live watch goes on"))
        self.set_exclusive(owner)
        locks = list(self.arbiter.locks.values())
        if not hasattr(self, "lock_pill"):
            return
        if not locks:
            self.lock_pill.hide()
            return
        main = lk or next((x for x in locks if x.mode == A.EXCLUSIVE), locks[0])
        text = ("LINK · " if main.mode == A.LINK else main.mode.upper() + " · ") + main.label
        if main.mode != A.LINK:
            text += " · " + main.what()
        if len(locks) > 1:
            text += f"  +{len(locks) - 1}"
        self.lock_pill.set(text, "err" if main.mode == A.LINK else "warn")
        self.lock_pill.setToolTip("\n".join(x.describe() for x in locks) + "\n\n" +
                                  tr("Click to take a lock away from an interface that hangs"))
        self.lock_pill.show()

    def _lock_menu(self):
        """Locks of the IP interfaces; the user can take one away (force release)."""
        locks = list(self.arbiter.locks.values())
        if not locks:
            return
        menu = QMenu(self)
        for lk in locks:
            menu.addAction(tr("Force release: {0}").format(lk.describe()),
                           lambda lk=lk: self.force_release([lk.id]))
        if len(locks) > 1:
            menu.addSeparator()
            menu.addAction(tr("Force release all"), lambda: self.force_release(None))
        menu.exec(self.lock_pill.mapToGlobal(self.lock_pill.rect().bottomLeft()))

    def force_release(self, ids=None):
        """Take locks away from their interfaces (after asking). The interfaces are told
        ("locks_lost", reason "forced"); what they were doing may be cut in the middle."""
        locks = [lk for lk in self.arbiter.locks.values() if ids is None or lk.id in ids]
        if not locks:
            return False
        text = "\n".join(f"• {lk.describe()}" for lk in locks)
        if not ui.confirm(self, tr("Force release"),
                          tr("Take these locks away from their interfaces?\n{0}\n\n"
                             "What they are doing (a capture, a program load) may be cut in the middle.")
                          .format(text), ok=tr("Force release")):
            return False
        if self.service is not None:
            self.service.force_release(None if ids is None else set(ids))
        else:
            for lk in locks:
                self.arbiter.release(lk.id)
        return True

    def _locked_out(self, addrs, quiet=False):
        """An IP interface holds a window with one of `addrs` (or the link): say so; True: don't access."""
        lk = self.arbiter.blocker(self, addrs)
        if lk is not None and not quiet:
            self.status(tr("{0} is locked by {1} ({2})").format(lk.what(), lk.label, lk.mode))
        return lk is not None

    def _guard_ok(self, write_addrs):
        """Writes inside a window an IP interface guards (e.g. an autonomous test): ask first, then tell
        the interface and the traffic log. True: write."""
        hits = self.arbiter.guards(self, write_addrs)
        if not hits:
            return True
        names = "\n".join(f"• {lk.label}: {lk.what()}" for lk, _a in hits)
        if not ui.confirm(self, tr("Guarded registers"),
                          tr("These writes go into registers another interface is using:\n{0}\n\n"
                             "It may disturb what it is doing. Write anyway?").format(names),
                          ok=tr("Write anyway")):
            return False
        if self.service is not None:
            self.service._guard_notice(self, write_addrs, tr("Debug Bridge"))
        else:
            for lk, addrs in hits:
                self._log.emit("WARN", tr("Debug Bridge wrote inside {0}, guarded by {1}").format(lk.what(), lk.label))
        return True

    def add_config_rows(self, rows):
        """rows: (group, ip, register, value); shown in the Config tab."""
        for group, ipn, regn, value in rows:
            self.config.append({"key": (group, ipn, regn), "value": value & 0xFFFFFFFF})
        self._fill_config(len(self.config) - 1, rebuild=True)
        self.rtabs.show_page(self.cfg_tab)

    # ================================================================ tree menu
    def _cur_key(self):
        if self.reg is None:
            return None
        if self.group == "raw":
            return ("raw", hex32(self.ip.base), "DATA")
        return (self.group, self.ip.name, self.reg.name)

    def _resolve(self, key):
        """(ip, reg) for a (group, ip, reg) key, or (None, None)."""
        group, ipn, regn = key
        if group == "raw":
            ip = raw_ip(parse_int(ipn))
        else:
            ip = self._find_ip(group, ipn)
        reg = ip.get_register(regn) if ip else None
        return ip, reg

    def _tree_menu(self, pos):
        it = self.tree.itemAt(pos)
        key = it.data(0, ROLE) if it else None
        if not key or key[0] in ("raw", "bridge"):
            return
        m = QMenu(self)
        ip = self._find_ip(key[0], key[1])
        if ip is None:
            return
        if ip.panel:
            info = self.ifaces.get(ip.panel)
            m.addAction(tr("Open {0}…").format(info.label(language()) if info else tr("IP interface")),
                        lambda: self.open_panel(key[0], key[1]))
            m.addSeparator()
        regs = [(key[0], ip.name, r.name) for r in ip.registers if r.readable]
        m.addAction(tr("Read all"), lambda: (self.tree.setCurrentItem(it), self.read_all()))
        m.addAction(tr("Watch all its registers ({0})").format(len(regs)), lambda: self.add_watch(regs))
        self._edit_actions(m, key, ip, None)
        m.exec(self.tree.viewport().mapToGlobal(pos))

    def _regs_menu(self, pos):
        it = self.regs.itemAt(pos)
        key = it.data(0, ROLE) if it else None
        if not key or key[0] == "raw":
            return
        ip, reg = self._resolve(key)
        if reg is None:
            return
        self.regs.setCurrentItem(it)
        m = QMenu(self)
        if reg.readable:
            m.addAction(tr("Read"), self.read_reg).setEnabled(self.read_btn.isEnabled())
            m.addAction(tr("Add to live watch"), lambda: self.add_watch([key]))
        if reg.writable:
            m.addAction(tr("Add to config (with the reset value)"),
                        lambda: self.add_config(key, reg.reset & ~reg.mask_of("PULSE", "W1C")))
        m.addAction(tr("Copy address"), lambda: QApplication.clipboard().setText(hex32(ip.address(reg))))
        self._edit_actions(m, key, ip, reg.name)
        m.exec(self.regs.viewport().mapToGlobal(pos))

    def _edit_actions(self, m, key, ip, reg_name):
        if key[0] == "project" and ip.ref:
            m.addSeparator()
            m.addAction(tr("Edit register map (Register Map Editor)…"),
                        lambda: self.edit_register_map(ip.ref, reg_name))
            m.addAction(tr("Edit its address (System Builder)…"), lambda: self.edit_address_map(ip.name))
        if key[0] == "extra":
            m.addSeparator()
            m.addAction(tr("Remove extra IP"), self.remove_extra)

    def _decode(self, reg, v):
        parts = []
        for f in sorted(reg.fields, key=lambda f: -f.lsb):
            fv = f.extract(v)
            meaning = f.read_meaning(fv)
            parts.append(f"{f.name}={meaning or N.format_value(fv, f.width, f.fmt, f.meanings())}")
        return "  ".join(parts)

    # ================================================================ detail trees (watch / config)
    @staticmethod
    def _detail_tree(headers, stretch):
        tree = QTreeWidget()
        tree.setHeaderLabels(headers)
        tree.setAlternatingRowColors(True)
        tree.setUniformRowHeights(True)
        tree.setExpandsOnDoubleClick(False)
        tree.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        tree.header().setStretchLastSection(False)
        tree.header().setSectionResizeMode(stretch, QHeaderView.ResizeMode.Stretch)
        tree.itemClicked.connect(lambda it, _c: it.childCount() and it.setExpanded(not it.isExpanded()))
        return tree

    def _field_rows(self, parent, reg, value, cols, other=None):
        """Child rows of a register: one per bit field with its value in the field's type and its
        meaning. cols = (name, bits, value, meaning[, other]); other: a second value (e.g. the one
        on the device) shown in cols[4]."""
        mono = theme.mono_font()
        muted = theme.manager().color("muted")
        fields = sorted(reg.fields, key=lambda f: -f.lsb)
        while parent.childCount() < len(fields):
            parent.addChild(QTreeWidgetItem())
        while parent.childCount() > len(fields):
            parent.removeChild(parent.child(parent.childCount() - 1))
        for k, f in enumerate(fields):
            ch = parent.child(k)
            ch.setText(cols[0], f.name)
            ch.setText(cols[1], f.bits)
            ch.setFont(cols[1], mono)
            ch.setForeground(cols[1], muted)
            if value is None:
                ch.setText(cols[2], "")
                ch.setText(cols[3], single_line(f.desc))
                ch.setForeground(cols[3], muted)
            else:
                fv = f.extract(value)
                ch.setText(cols[2], N.format_value(fv, f.width, f.fmt, f.meanings()))
                ch.setFont(cols[2], mono)
                meaning = f.read_meaning(fv)
                ch.setText(cols[3], meaning or single_line(f.desc))
                ch.setForeground(cols[3], theme.manager().color("text") if meaning else muted)
            if len(cols) > 4:
                ch.setText(cols[4], "" if other is None else
                           N.format_value(f.extract(other), f.width, f.fmt, f.meanings()))
                ch.setFont(cols[4], mono)
                differs = other is not None and value is not None and f.kind not in ("PULSE", "W1C") \
                    and f.extract(other) != f.extract(value)
                ch.setForeground(cols[4], theme.manager().color("danger" if differs else "text"))

    def _reg_name(self, key, ip, reg):
        if reg is None:
            return tr("{0}.{1} (not found)").format(key[1], key[2])
        return tr("Raw {0}").format(hex32(ip.base)) if key[0] == "raw" else f"{ip.name}.{reg.name}"

    # ================================================================ live watch
    def _build_watch_tab(self):
        tab = QWidget()
        lay = QVBoxLayout(tab)
        lay.setContentsMargins(16, 12, 16, 12)
        lay.setSpacing(8)
        row = QHBoxLayout()
        row.setSpacing(6)
        self.poll_btn = ui.button(tr("Start"), "play", "primary", self.toggle_poll, tr("Read continuously at the selected period"))
        row.addWidget(self.poll_btn)
        row.addWidget(ui.label(tr("Period"), "muted"))
        self.period_sp = QSpinBox()
        self.period_sp.setRange(20, 60000)
        self.period_sp.setSingleStep(50)
        self.period_sp.setValue(500)
        self.period_sp.setSuffix(" ms")
        self.period_sp.valueChanged.connect(lambda v: (self.poll_timer.setInterval(v), self._update_watch_controls()))
        row.addWidget(self.period_sp)
        row.addWidget(ui.button(tr("Read once"), "read", "ghost", self._poll, tr("Read the listed registers once")))
        row.addStretch(1)
        self.watch_info = ui.label("", "muted")
        row.addWidget(self.watch_info)
        row.addWidget(ui.button(tr("Expand all"), None, "ghost", lambda: self.watch_tree.expandAll()))
        row.addWidget(ui.button(tr("Collapse all"), None, "ghost", lambda: self.watch_tree.collapseAll()))
        row.addWidget(ui.button(tr("Remove"), None, "ghost", self.remove_watch, tr("Stop watching the selected register")))
        row.addWidget(ui.button(tr("Clear"), None, "ghost", self.clear_watch, tr("Clear the list")))
        lay.addLayout(row)
        self.watch_tree = self._detail_tree([tr("Register / bit field"), tr("Address / bits"), tr("Value"), tr("Meaning"),
                                             tr("Last change"), tr("Last read"), tr("Read")], 3)
        self.watch_tree.itemDoubleClicked.connect(self._watch_open)
        self.watch_tree.setToolTip(tr("Click: expand / collapse bit fields · double-click: open in the Register tab"))
        self.watch_tree.currentItemChanged.connect(lambda *_: self._fill_history())

        hist = QWidget()
        hl = QVBoxLayout(hist)
        hl.setContentsMargins(0, 6, 0, 0)
        hl.setSpacing(6)
        hrow = QHBoxLayout()
        hrow.setSpacing(6)
        self.hist_title = ui.label(tr("HISTORY"), "section")
        hrow.addWidget(self.hist_title)
        hrow.addStretch(1)
        self.hist_changes = QCheckBox(tr("Changes only"))
        self.hist_changes.setChecked(True)
        self.hist_changes.toggled.connect(lambda *_: self._fill_history())
        hrow.addWidget(self.hist_changes)
        hrow.addWidget(ui.button(tr("Export to CSV…"), "save", "ghost", self.export_history,
                                 tr("Write the log of every watched register to a CSV file")))
        hrow.addWidget(ui.button(tr("Clear history"), None, "ghost", self.clear_history))
        hl.addLayout(hrow)
        self.hist_tree = self._detail_tree([tr("Time"), tr("Value"), tr("Changed bit fields"), tr("Bit fields")], 3)
        self.hist_tree.setToolTip(tr("Click: expand / collapse the bit fields at that moment"))
        hl.addWidget(self.hist_tree, 1)

        wsplit = QSplitter(Qt.Orientation.Vertical)
        wsplit.addWidget(self.watch_tree)
        wsplit.addWidget(hist)
        wsplit.setSizes([300, 300])
        lay.addWidget(wsplit, 1)
        self._hist_pending = False
        return tab

    # ---------------------------------------------------------------- watch history
    def _sel_watch(self):
        i = self._watch_index(self.watch_tree.currentItem()) if hasattr(self, "watch_tree") else -1
        return self.watch[i] if 0 <= i < len(self.watch) else None

    def _schedule_history(self):
        """Throttle history refreshes while polling fast."""
        if not self._hist_pending:
            self._hist_pending = True
            QTimer.singleShot(300, self._fill_history)

    def _fill_history(self):
        self._hist_pending = False
        if not hasattr(self, "hist_tree"):
            return
        w = self._sel_watch()
        tree = self.hist_tree
        tree.clear()
        if w is None:
            self.hist_title.setText(tr("HISTORY · select a register"))
            return
        ip, reg = self._resolve(w["key"])
        samples = list(w["history"])
        rows, prev = [], None
        for ts, v in samples:
            changed = prev is None or v != prev
            if changed or not self.hist_changes.isChecked():
                rows.append((ts, v, prev))
            prev = v
        self.hist_title.setText(tr("HISTORY · {0} · {1} reads, {2} changes").format(self._reg_name(w['key'], ip, reg), len(samples), sum(1 for i in range(len(samples)) if i == 0 or samples[i][1] != samples[i - 1][1])))
        mono = theme.mono_font()
        accent = theme.manager().color("accent")
        for ts, v, prev in reversed(rows[-HISTORY_SHOWN:]):
            diff = []
            if reg is not None and prev is not None:
                diff = [f.name for f in sorted(reg.fields, key=lambda f: -f.lsb) if f.extract(v) != f.extract(prev)]
            it = QTreeWidgetItem([datetime.datetime.fromtimestamp(ts).strftime("%H:%M:%S.%f")[:-3], hex32(v),
                                  ", ".join(diff) if prev is not None else tr("first read"),
                                  self._decode(reg, v) if reg is not None else ""])
            it.setFont(0, mono)
            it.setFont(1, mono)
            if diff:
                it.setForeground(2, accent)
            tree.addTopLevelItem(it)
            if reg is not None:
                self._field_rows(it, reg, v, (0, 1, 1, 3))
                for k in range(it.childCount()):          # keep the time column for the field name
                    ch = it.child(k)
                    f = sorted(reg.fields, key=lambda f: -f.lsb)[k]
                    ch.setText(0, f"{f.name} {f.bits}")
                    ch.setText(1, N.format_value(f.extract(v), f.width, f.fmt, f.meanings()))
                    if prev is not None and f.extract(v) != f.extract(prev):
                        ch.setForeground(1, accent)
        for c in (0, 1, 2):
            tree.resizeColumnToContents(c)

    def clear_history(self):
        for w in self.watch:
            w["history"].clear()
        self._fill_history()

    def export_history(self):
        if not any(w["history"] for w in self.watch):
            QMessageBox.information(self, self.title, tr("Nothing recorded yet: start live watch."))
            return
        path, _ = QFileDialog.getSaveFileName(self, tr("Live watch log"),
                                              os.path.join(os.path.dirname(self.ctx.path or ROOT),
                                                           time.strftime("watch_%Y%m%d_%H%M%S.csv")), "CSV (*.csv)")
        if not path:
            return
        try:
            with open(path, "w", newline="", encoding="utf-8") as fh:
                wr = csv.writer(fh)
                wr.writerow([tr("Time"), "Register", tr("Address"), tr("Value"), tr("Bit fields")])
                rows = []
                for w in self.watch:
                    ip, reg = self._resolve(w["key"])
                    name = self._reg_name(w["key"], ip, reg)
                    addr = hex32(ip.address(reg)) if reg else ""
                    for ts, v in w["history"]:
                        rows.append((ts, name, addr, hex32(v), self._decode(reg, v) if reg else ""))
                for ts, *rest in sorted(rows):
                    wr.writerow([datetime.datetime.fromtimestamp(ts).isoformat(timespec="milliseconds"), *rest])
        except OSError as exc:
            return self.error(tr("Could not save"), exc)
        self.status(tr("Log exported: {0}").format(path))

    def add_watch(self, keys):
        have = {w["key"] for w in self.watch}
        added = 0
        for key in keys:
            if key and key not in have:
                ip, reg = self._resolve(key)
                if reg is not None and reg.read_changes:      # a read clears / sets it: not watched
                    continue
                cached = self.reads.get(ip.address(reg)) if reg else None
                self.watch.append({"key": key, "value": cached[0] if cached else None, "changed": None,
                                   "read": cached[1] if cached else None, "count": 0, "flash": False,
                                   "history": collections.deque(maxlen=HISTORY_MAX)})
                added += 1
        self._fill_watch()
        self.status(tr("{0} registers added to live watch").format(added))

    def _watch_index(self, item):
        while item is not None and item.parent() is not None:
            item = item.parent()
        return self.watch_tree.indexOfTopLevelItem(item) if item is not None else -1

    def _watch_open(self, item, _col=0):
        i = self._watch_index(item)
        if 0 <= i < len(self.watch):
            self._goto(self.watch[i]["key"])
            self.rtabs.show_page(self.reg_card)

    def remove_watch(self):
        i = self._watch_index(self.watch_tree.currentItem())
        if 0 <= i < len(self.watch):
            del self.watch[i]
            self._fill_watch(rebuild=True)
            self._fill_history()

    def clear_watch(self):
        self.watch.clear()
        self._fill_watch(rebuild=True)
        self._fill_history()

    def toggle_poll(self):
        if self.poll_timer.isActive():
            self.poll_timer.stop()
        elif self.link.connected and self.watch:
            self.poll_timer.start(self.period_sp.value())
            self._poll()
        self._update_watch_controls()

    def _update_watch_controls(self):
        if not hasattr(self, "poll_btn"):
            return
        running = self.poll_timer.isActive()
        if running and not self.link.connected:
            self.poll_timer.stop()
            running = False
        self.poll_btn.setText(tr("Stop") if running else tr("Start"))
        self.poll_btn.setEnabled(self.link.connected and bool(self.watch))
        n = len(self.watch)
        lk = self.arbiter.link_holder(exclude=self)
        if running and lk is not None:
            text = tr("{0} registers · paused: {1} holds the link").format(n, lk.label)
        elif running:
            text = tr("{0} registers · every {1} ms").format(n, self.period_sp.value())
        else:
            text = tr("{0} registers").format(n)
        self.watch_info.setText(text if n else tr("Add with the Watch button on the Register tab or by right-clicking the tree"))

    def _poll(self):
        if self._polling or not self.link.connected or not self.watch or self._exclusive is not None:
            # while an interface holds the link the timer keeps going and the watch goes on afterwards
            if self._exclusive is not None:
                self._update_watch_controls()
            return
        rows = list(self.watch)
        targets = []
        for w in rows:
            ip, reg = self._resolve(w["key"])
            # a register a read changes (rclr / rset) is not polled: it is read only on request
            a = ip.address(reg) if ip and reg and reg.readable and not reg.read_changes else None
            # a register inside a window another interface holds is skipped, the others go on
            targets.append(None if a is None or self.arbiter.blocker(self, [a]) else a)
        if not any(a is not None for a in targets):
            return
        self._polling = True

        unique = list(dict.fromkeys(a for a in targets if a is not None))

        def job():
            self.link.quiet = True
            try:
                return {a: self.link.read(a) for a in unique}
            finally:
                self.link.quiet = False

        def ok(by_addr):
            self._polling = False
            for w, a in zip(rows, targets):
                if a is not None and w in self.watch:
                    w["count"] += 1
            for a, v in by_addr.items():
                self._record(a, v, tr("live watch"))

        def err(exc):
            self._polling = False
            self.poll_timer.stop()
            self._update_watch_controls()
            self.error(tr("Live watch stopped"), exc)
        self.bus.run(self._as(tr("Live watch"), job), ok, err)

    def _fill_watch(self, rebuild=False):
        if not hasattr(self, "watch_tree"):
            return
        self._regs_timer.start()          # the watch dots of the register list
        t = theme.manager().tokens
        mono = theme.mono_font()
        tree = self.watch_tree
        if rebuild or tree.topLevelItemCount() != len(self.watch):
            open_keys = {self.watch[i]["key"] for i in range(min(len(self.watch), tree.topLevelItemCount()))
                         if tree.topLevelItem(i).isExpanded()} if not rebuild else set()
            tree.clear()
            for w in self.watch:
                it = QTreeWidgetItem()
                tree.addTopLevelItem(it)
                it.setExpanded(w["key"] in open_keys)
        for i, w in enumerate(self.watch):
            it = tree.topLevelItem(i)
            ip, reg = self._resolve(w["key"])
            v = w["value"]
            texts = [self._reg_name(w["key"], ip, reg), hex32(ip.address(reg)) if reg else "",
                     hex32(v) if v is not None else "", self._decode(reg, v) if reg and v is not None else "",
                     w["changed"] or "", w.get("read") or "", str(w["count"])]
            for c, text in enumerate(texts):
                it.setText(c, text)
                it.setForeground(c, QColor(t["danger"] if reg is None else
                                           (t["accent"] if w["flash"] and c in (2, 3) else t["text"])))
            bold = it.font(0)
            bold.setBold(True)
            it.setFont(0, bold)
            for c in (1, 2):
                f = QFont(mono)
                f.setBold(w["flash"] and c == 2)
                it.setFont(c, f)
            if reg is not None:
                self._field_rows(it, reg, v, (0, 1, 2, 3))
        for c in (0, 1, 2, 4, 5, 6):
            tree.resizeColumnToContents(c)
        self._update_watch_controls()

    def _goto(self, key):
        """Select a register in the address map."""
        if key[0] == "raw":
            self.open_raw(parse_int(key[1]))
            self._raw_addr_changed()
            return
        self.select_key(key)

    # ================================================================ config
    def _build_config_tab(self):
        tab = QWidget()
        lay = QVBoxLayout(tab)
        lay.setContentsMargins(16, 12, 16, 12)
        lay.setSpacing(8)
        row = QHBoxLayout()
        row.setSpacing(6)
        self.send_btn = ui.button(tr("Send to device"), "write", "primary", self.send_config,
                                  tr("Write the listed values in order"))
        row.addWidget(self.send_btn)
        self.capture_btn = ui.button(tr("Read from device"), "read", "ghost", self.capture_config,
                                     tr("Take the current values of the listed registers from the device"))
        row.addWidget(self.capture_btn)
        self.compare_btn = ui.button(tr("Compare"), None, "ghost", self.compare_config,
                                     tr("Read the device's values; the config values do not change"))
        row.addWidget(self.compare_btn)
        row.addSpacing(8)
        row.addWidget(ui.button(tr("Open…"), "folder", "ghost", self.open_config))
        row.addWidget(ui.button(tr("Save"), "save", "ghost", self.save_config_file,
                                tr("Save to a config file (asks where the first time)")))
        row.addWidget(ui.button(tr("Save as…"), None, "ghost", lambda: self.save_config_file(True)))
        row.addStretch(1)
        self.cfg_info = ui.label("", "muted")
        row.addWidget(self.cfg_info)
        row.addWidget(ui.button("↑", None, "ghost", lambda: self.move_config(-1)))
        row.addWidget(ui.button("↓", None, "ghost", lambda: self.move_config(1)))
        row.addWidget(ui.button(tr("Delete"), None, "ghost", self.delete_config))
        lay.addLayout(row)
        self.cfg_tree = self._detail_tree(["#", tr("Register / bit field"), tr("Address / bits"), tr("Value"), tr("Meaning"),
                                           tr("On device (last read)")], 4)
        self.cfg_tree.itemDoubleClicked.connect(lambda it, _c: self.load_config_row(self._cfg_index(it)))
        self.cfg_tree.setToolTip(tr("Click: expand / collapse bit fields · double-click: edit in the Register tab"))
        lay.addWidget(self.cfg_tree, 1)
        return tab

    def _cfg_index(self, item):
        while item is not None and item.parent() is not None:
            item = item.parent()
        return self.cfg_tree.indexOfTopLevelItem(item) if item is not None else -1

    def add_config(self, key, value):
        self.config.append({"key": key, "value": value & 0xFFFFFFFF})
        self._fill_config(len(self.config) - 1, rebuild=True)

    def config_from_panel(self):
        if self.reg is None or self.staged is None:
            return
        key = self._cur_key()
        if self.cfg_edit is not None and self.cfg_edit < len(self.config) and self.config[self.cfg_edit]["key"] == key:
            self.config[self.cfg_edit]["value"] = self.staged
            row = self.cfg_edit
            self.cfg_edit = None
            self._fill_config(row)
            self.status(tr("Config row updated"))
        else:
            self.add_config(key, self.staged)
            self.status(tr("Added to config: {0} (Config tab)").format(hex32(self.staged)))
        self._update_controls()

    def load_config_row(self, r):
        """Open a config row in the Register tab; "Config satırını güncelle" writes it back."""
        if not 0 <= r < len(self.config):
            return
        row = self.config[r]
        self._goto(row["key"])
        if self.reg is None or self._cur_key() != row["key"]:
            return
        self.cfg_edit = r
        self.staged = row["value"]
        self.value_ed.setText(hex32(self.staged))
        self._fill_fields()
        self._update_controls()
        self.rtabs.show_page(self.reg_card)
        self.status(tr("Editing config row {0}: change the bit fields, then Update config row").format(r + 1))

    def delete_config(self):
        r = self._cfg_index(self.cfg_tree.currentItem())
        if 0 <= r < len(self.config):
            del self.config[r]
            self.cfg_edit = None
            self._fill_config(min(r, len(self.config) - 1), rebuild=True)

    def move_config(self, d):
        r = self._cfg_index(self.cfg_tree.currentItem())
        if 0 <= r < len(self.config) and 0 <= r + d < len(self.config):
            self.config[r], self.config[r + d] = self.config[r + d], self.config[r]
            self.cfg_edit = None
            self._fill_config(r + d, rebuild=True)

    def _fill_config(self, select=None, rebuild=False):
        if not hasattr(self, "cfg_tree"):
            return
        t = theme.manager().tokens
        mono = theme.mono_font()
        tree = self.cfg_tree
        if rebuild or tree.topLevelItemCount() != len(self.config):
            tree.clear()
            for _ in self.config:
                tree.addTopLevelItem(QTreeWidgetItem())
        for r, row in enumerate(self.config):
            it = tree.topLevelItem(r)
            ip, reg = self._resolve(row["key"])
            cached = self.reads.get(ip.address(reg)) if reg is not None else None
            dev = f"{hex32(cached[0])} · {cached[1]}" if cached else ""
            texts = [str(r + 1), self._reg_name(row["key"], ip, reg), hex32(ip.address(reg)) if reg else "",
                     hex32(row["value"]), self._decode(reg, row["value"]) if reg else "", dev]
            for c, text in enumerate(texts):
                it.setText(c, text)
                it.setForeground(c, QColor(t["danger"] if reg is None else t["text"]))
            if cached:
                same = (cached[0] & ~reg.mask_of("PULSE", "W1C")) == (row["value"] & ~reg.mask_of("PULSE", "W1C"))
                it.setForeground(5, QColor(t["success"] if same else t["danger"]))
                it.setToolTip(5, tr("The device value equals the config") if same else tr("The device value differs from the config"))
            bold = it.font(1)
            bold.setBold(True)
            it.setFont(1, bold)
            for c in (2, 3, 5):
                it.setFont(c, mono)
            if reg is not None:
                self._field_rows(it, reg, row["value"], (1, 2, 3, 4, 5), cached[0] if cached else None)
        for c in (0, 1, 2, 3, 5):
            tree.resizeColumnToContents(c)
        if select is not None and 0 <= select < len(self.config):
            tree.setCurrentItem(tree.topLevelItem(select))
        self._update_config_controls()

    def _update_config_controls(self):
        if not hasattr(self, "send_btn"):
            return
        ok = bool(self.link.connected and self._exclusive is None and self.config)
        for b in (self.send_btn, self.capture_btn, self.compare_btn):
            b.setEnabled(ok)
        n = len(self.config)
        self.cfg_info.setText((tr("{0} writes").format(n) + (f" · {os.path.basename(self.cfg_path)}" if self.cfg_path else ""))
                              if n else tr("Add rows with the Add to config button on the Register tab"))

    def send_config(self):
        if not self.link.connected or self._exclusive is not None:
            return
        rows = []
        for row in self.config:
            ip, reg = self._resolve(row["key"])
            if not reg:
                return self.error(tr("Could not send"), tr("{0}.{1} is not in the address map").format(row['key'][1], row['key'][2]))
            rows.append((f"{ip.name}.{reg.name}", ip.address(reg), row["value"], reg.readable))

        read_addrs = list(dict.fromkeys(addr for _n, addr, _v, readable in rows if readable))
        if self._locked_out([a for _n, a, _v, _r in rows]) or not self._guard_ok([a for _n, a, _v, _r in rows]):
            return

        def job():
            for name, addr, value, _r in rows:
                self.link.write(addr, value)
            return [(addr, self.link.read(addr)) for addr in read_addrs]

        def ok(readback):
            for _n, addr, value, _r in rows:
                self.last_written[addr] = value
            self.status(tr("Config sent: {0} writes").format(len(rows)))
            self._log.emit("INFO", tr("Config sent ({0} writes)").format(len(rows)))
            for addr, v in readback:
                self._record(addr, v, tr("config read-back"))
        self.bus.run(self._as("Config", job), ok, lambda e: self.error(tr("Could not send the config"), e))

    def _read_config_targets(self, on_done):
        if not self.link.connected or self._exclusive is not None:
            return
        targets = []
        for row in self.config:
            ip, reg = self._resolve(row["key"])
            if reg and reg.readable:
                targets.append((row, ip.address(reg), reg.mask_of("PULSE", "W1C")))
        if self._locked_out([a for _r, a, _c in targets]):
            return

        def job():
            return [(row, a, clear, self.link.read(a)) for row, a, clear in targets]

        def ok(values):
            for _row, a, _clear, v in values:
                self._record(a, v, "config")
            on_done(values)
        self.bus.run(self._as("Config", job), ok, lambda e: self.error(tr("Could not read"), e))

    def capture_config(self):
        def done(values):
            for row, _a, clear, v in values:
                if row in self.config:
                    row["value"] = v & ~clear & 0xFFFFFFFF
            self._fill_config()
            self.status(tr("{0} values taken from the device (write-only registers unchanged)").format(len(values)))
        self._read_config_targets(done)

    def compare_config(self):
        self._read_config_targets(lambda values: self.status(
            tr("{0} registers read; differing ones are red in the On device column").format(len(values))))

    def open_config(self):
        path, _ = QFileDialog.getOpenFileName(self, tr("Config file"), os.path.dirname(self.cfg_path or self.ctx.path or ROOT),
                                              "Config (*.axcfg.json);;JSON (*.json)")
        if not path:
            return
        try:
            writes = load_config(path)
        except Exception as exc:  # noqa: BLE001
            return self.error(tr("Could not open"), exc)
        self.config = []
        for ipn, regn, value in writes:
            group = "extra" if any(x.name == ipn for x in self._extra()) and not self.ctx.project.get_instance(ipn) \
                else "project"
            self.config.append({"key": (group, ipn, regn), "value": value})
        self.cfg_path, self.cfg_edit = path, None
        self._fill_config(rebuild=True)
        self.rtabs.show_page(self.cfg_tab)

    def save_config_file(self, as_new=False):
        """Kaydet: the config's file (asks only the first time); Farklı kaydet: another file."""
        path = self.cfg_path
        if as_new or not path:
            path, _ = QFileDialog.getSaveFileName(self, tr("Config file"),
                                                  self.cfg_path or os.path.join(os.path.dirname(self.ctx.path or ROOT),
                                                                                "config.axcfg.json"),
                                                  "Config (*.axcfg.json)")
            if not path:
                return
        writes = [(row["key"][1], row["key"][2], row["value"]) for row in self.config if row["key"][0] != "raw"]
        try:
            save_config(path, writes)
        except OSError as exc:
            return self.error(tr("Could not save"), exc)
        self.cfg_path = path
        skipped = len(self.config) - len(writes)
        self.status(tr("Saved: {0}").format(path) + (tr(" ({0} raw address rows were not written to the file)").format(skipped) if skipped else ""))
        self._update_config_controls()

    # ================================================================ read all
    def read_all(self):
        """Read every readable register of the selected block (one job; the ones in a window another
        interface holds are skipped, and so are the ones a read changes: those are read one by one)."""
        ip = self._block_ip()
        if ip is None or not self.link.connected or self._exclusive is not None:
            return
        regs = [r for r in ip.registers if r.readable and not r.read_changes]
        changing = sum(1 for r in ip.registers if r.readable and r.read_changes)
        addrs = [ip.address(r) for r in regs]
        free = [a for a in addrs if not self.arbiter.blocker(self, [a])]
        if not free:
            if addrs:
                self._locked_out(addrs)
            return
        skipped = len(addrs) - len(free)

        def ok(values):
            self.record_many(list(zip(free, values)), (), tr("read all"))
            self.status(tr("{0}: {1} registers read").format(ip.name, len(free)) +
                        (tr(" · {0} locked, skipped").format(skipped) if skipped else "") +
                        (tr(" · {0} cleared or set by a read, skipped").format(changing) if changing else ""))
        self.bus.run(self._as(tr("Read all"), lambda: [self.link.read(a) for a in free]), ok,
                     lambda e: self.error(tr("Read error"), e))

    def _as(self, source, fn):
        """A bus job whose transactions the traffic shows as made by `source` (with the time it
        waited in the queue)."""
        queued = time.monotonic()

        def job():
            self.link.source = source
            self.link.req_t = queued
            try:
                return fn()
            finally:
                self.link.source = tr("Debug Bridge")
                self.link.req_t = None
        return job

    # ================================================================ search
    def _build_search_index(self):
        """(kind, text to match, key, address, where, detail) of every block, register, field
        and value meaning."""
        out = []
        for group, ips in (("project", self.ctx.address_ips()), ("extra", self._extra())):
            for ip in ips:
                path = next((" › ".join(p) for lo, _hi, g, other, p in self._addr_index
                             if g == group and other.name == ip.name and lo == ip.base), ip.name)
                parent = path.rsplit(" › ", 1)[0] if " › " in path else ""
                out.append(("block", ip.name, ip.desc, (group, ip.name, None), ip.base, parent, "", ""))
                for reg in ip.registers:
                    a = ip.address(reg)
                    out.append(("reg", reg.name, reg.desc, (group, ip.name, reg.name), a, ip.name, "", ""))
                    for f in reg.fields:
                        out.append(("field", f.name, f.desc, (group, ip.name, reg.name), a,
                                    f"{ip.name}.{reg.name}", f.bits, f.name))
                        for val, meaning in (f.meanings() or {}).items():
                            out.append(("value", str(meaning), "", (group, ip.name, reg.name), a,
                                        f"{ip.name}.{reg.name}.{f.name}", f"= {val}", f.name))
        return out

    def search(self, text):
        """Results for `text`: [(kind, label, key, address, where, detail, field)], best first. A number
        (0x… or hex digits) finds the block and register at that address."""
        q = text.strip()
        if not q:
            return []
        if self._search_index is None:
            self._search_index = self._build_search_index()
        res = []
        num = None
        try:
            num = int(q, 0) if q.lower().startswith("0x") else (int(q, 16) if len(q) >= 4 and all(
                c in "0123456789abcdefABCDEF_" for c in q) else None)
        except ValueError:
            num = None
        if num is not None and 0 <= num <= 0xFFFFFFFF:
            hit = self._where(num)
            if hit:
                group, ip, path = hit
                reg = next((r for r in ip.registers if ip.address(r) == num & 0xFFFFFFFC), None)
                key = (group, ip.name, reg.name if reg else None)
                res.append((0, ("addr", f"{ip.name}.{reg.name}" if reg else ip.name, key, num & 0xFFFFFFFC,
                                " › ".join(path), tr("at this address") if reg else tr("inside this block"), "")))
            res.append((1, ("raw", tr("Raw access at {0}").format(hex32(num & 0xFFFFFFFC)),
                            ("raw", hex32(num & 0xFFFFFFFC), "DATA"), num & 0xFFFFFFFC, "", "", "")))
        ql = q.lower()
        rank_kind = {"block": 0, "reg": 1, "field": 2, "value": 3}
        for kind, name, desc, key, addr, where, detail, fname in self._search_index:
            n = name.lower()
            if n == ql:
                score = 10
            elif n.startswith(ql):
                score = 20
            elif ql in n:
                score = 30
            elif ql in where.lower():
                score = 40
            elif desc and ql in desc.lower():
                score = 50
            else:
                continue
            res.append((score + rank_kind[kind], (kind, name, key, addr, where, detail, fname)))
        res.sort(key=lambda r: r[0])
        return [r for _s, r in res[:SEARCH_MAX]]

    def _search(self, text):
        found = self.search(text)
        searching = bool(text.strip())
        self.tree.setVisible(not searching)
        self.results.setVisible(searching)
        self.results.clear()
        if not searching:
            return
        mono = theme.mono_font()
        muted = theme.manager().color("muted")
        kinds = {"block": tr("block"), "reg": tr("register"), "field": tr("field"), "value": tr("value"),
                 "addr": tr("address"), "raw": tr("raw")}
        for kind, name, key, addr, where, detail, fname in found:
            it = QTreeWidgetItem([f"{name}  {detail}".strip(), where, hex32(addr) if addr is not None else ""])
            it.setFont(2, mono)
            it.setForeground(1, muted)
            tip = f"{kinds[kind]}: {where + ' · ' if where else ''}{name} {detail}".strip()
            if addr is not None:
                tip += f"\n{hex32(addr)}"
            for c in range(3):
                it.setToolTip(c, tip)
            it.setData(0, ROLE, key)
            it.setData(1, ROLE, (kind, fname))
            self.results.addTopLevelItem(it)
        if not found:
            it = QTreeWidgetItem([tr("No match"), "", ""])
            it.setFlags(Qt.ItemFlag.ItemIsEnabled)
            it.setForeground(0, muted)
            self.results.addTopLevelItem(it)
        else:
            self.results.setCurrentItem(self.results.topLevelItem(0))

    def _search_enter(self):
        it = self.results.currentItem()
        if it is not None:
            self._open_result(it)

    def _open_result(self, it, _col=0):
        key = it.data(0, ROLE) if it else None
        if not key:
            return
        kind, fname = it.data(1, ROLE)
        self.select_key(tuple(key))
        if kind in ("field", "value"):          # bring the bit field into view
            for row in range(self.fields.rowCount()):
                if self.fields.item(row, F_NAME).text() == fname:
                    self.fields.scrollToItem(self.fields.item(row, F_NAME))
                    self.fields.item(row, F_NAME).setSelected(True)
        self.rtabs.show_page(self.reg_card)

    def focus_search(self):
        self.search_ed.setFocus()
        self.search_ed.selectAll()

    def eventFilter(self, obj, ev):
        if ev.type() == ev.Type.MouseButtonRelease and ev.button() == Qt.MouseButton.LeftButton:
            if obj is getattr(self, "conn_box", None):
                self.open_connection()
                return True
            st = getattr(self, "st", {})
            if obj in (st.get("load"), st.get("watch"), st.get("clients")):
                self.open_clients()
                return True
            if obj in (st.get("port"), st.get("proto"), st.get("board"), st.get("bytes")):
                self.open_connection(obj)
                return True
        if obj is getattr(self, "search_ed", None) and ev.type() == ev.Type.KeyPress and self.results.isVisible():
            k = ev.key()
            if k in (Qt.Key.Key_Down, Qt.Key.Key_Up):
                row = self.results.indexOfTopLevelItem(self.results.currentItem())
                row = max(0, min(self.results.topLevelItemCount() - 1, row + (1 if k == Qt.Key.Key_Down else -1)))
                self.results.setCurrentItem(self.results.topLevelItem(row))
                return True
            if k == Qt.Key.Key_Escape:
                self.search_ed.clear()
                return True
        return super().eventFilter(obj, ev)

    # ================================================================ detail windows
    def _view(self, name, cls):
        from axil_studio.tools import debug_bridge_views as V
        w = self.views.get(name)
        if w is None:
            w = getattr(V, cls)(self)
            self.views[name] = w
            w.destroyed.connect(lambda *_: self.views.pop(name, None))
        return w

    def open_traffic(self):
        w = self._view("traffic", "TrafficWindow")
        w.show()
        w.raise_()
        w.activateWindow()
        return w

    def open_clients(self):
        w = self._view("clients", "ClientsWindow")
        w.refresh()
        w.show()
        w.raise_()
        w.activateWindow()
        return w

    def open_connection(self, under=None):
        w = self._view("connection", "ConnectionPanel")
        w.popup_under(under or self.conn_box)
        return w

    # ================================================================ traffic
    def _where(self, addr):
        """(group, ip, path) of the block that holds `addr` (the innermost one), or None."""
        a = addr & 0xFFFFFFFC
        for lo, hi, group, ip, path in self._addr_index:
            if lo <= a < hi:
                return group, ip, path
        return None

    def reset_counters(self):
        """Connection statistics (the connection panel)."""
        self.cstats = {"rtts": collections.deque(maxlen=500), "timeouts": 0, "bus_errors": 0,
                       "last_err": None, "last_tx": None, "rx_hist": collections.deque(maxlen=61),
                       "bytes0": (getattr(self.link, "tx_bytes", 0) or 0, getattr(self.link, "rx_bytes", 0) or 0),
                       "since": self.cstats["since"] if hasattr(self, "cstats") else None}

    def _txn_in(self, t):
        if "seq" not in t:
            self._txn_seq += 1
            t["seq"] = self._txn_seq
            idle = t["op"] == "Z"
            t["raw"], self._raw_pending = ([], self._raw_pending) if idle else (self._raw_pending, [])
            t["dt"] = t["time"] - self._last_txn_t if self._last_txn_t and not idle else None
            if not idle:
                self._last_txn_t = t["time"]
            self.describe_txn(t)
            st = self.cstats
            if t.get("rtt") is not None:
                st["rtts"].append(t["rtt"])
            err = t.get("err")
            if err and self._lost is not None and t["op"] not in ("ERR", "WARN", "INFO"):
                self._lost["dropped"] += 1
            if err and t["op"] not in ("ERR", "WARN", "INFO"):
                if "imeout" in err or "zaman" in err.lower():
                    st["timeouts"] += 1
                else:
                    st["bus_errors"] += 1
                    hit = self._where(t["addr"]) if t.get("addr") is not None else None
                    st["last_err"] = (t["time"], err, self._reg_label(t["addr"], hit))
            if t["op"] not in ("ERR", "WARN", "INFO", "Z"):
                st["last_tx"] = t
            self.txn_log.append(t)
            for v in self.views.values():
                if hasattr(v, "txn_added"):
                    v.txn_added(t)
        if (t["quiet"] and not self.bg_chk.isChecked()) or t["op"] == "Z":
            return                              # idle characters: only in the traffic window
        self._txn_buf.append(t)
        if not self._txn_timer.isActive():
            self._txn_timer.start()

    def _reg_label(self, addr, hit=None):
        """BLOCK.REG of an address (or the address)."""
        if addr is None:
            return ""
        hit = hit or self._where(addr)
        if hit:
            _g, ip, _p = hit
            reg = next((r for r in ip.registers if ip.address(r) == addr), None)
            return f"{ip.name}.{reg.name}" if reg else f"{ip.name}+0x{addr - ip.base:X}"
        return hex32(addr)

    def describe_txn(self, x):
        """Texts of one transaction: dict(op, target, key, reg, decoded, addr, data, rtt, st), worked
        out once (a write is described against the value known when it happened)."""
        if "d" in x:
            return x["d"]
        x["d"] = self._describe(x)
        return x["d"]

    def _describe(self, x):
        op, addr, data, n = x["op"], x["addr"], x["data"], x["n"]
        ops = {"R": "RD ←", "W": "WR →", "RB": f"RD ← ×{n}", "WB": f"WR → ×{n}", "P": f"SCAN ×{n}",
               "T": "PING", "INFO": "INFO", "WARN": "WARN", "ERR": "ERR", "Z": "IDLE"}
        target = reg_name = decoded = data_text = addr_text = ""
        key = None
        if addr is not None:
            addr_text = hex32(addr)
            hit = self._where(addr)
            if hit:
                group, ip, path = hit
                target = " / ".join(path)
                reg = next((r for r in ip.registers if ip.address(r) == addr), None)
                if reg is not None:
                    key = (group, ip.name, reg.name)
                    reg_name = reg.name
                    if op == "W" and reg.fields:
                        wt = self._write_text(reg, addr, data)
                        decoded = wt.split(": ", 1)[1] if ": " in wt else ""
                    elif op == "R" and reg.fields and data is not None:
                        decoded = self._decode(reg, data)
                    if op in ("RB", "WB") and n > 1:
                        reg_name += " …"
                else:
                    reg_name = f"+0x{addr - ip.base:X}"
            else:
                target = tr("(no block)")
        if op in ("R", "W") and data is not None:
            data_text = hex32(data)
        elif op in ("RB", "WB") and data:
            data_text = " ".join(hex32(v) for v in data[:2]) + (" …" if len(data) > 2 else "")
        elif op == "P" and data:
            data_text = ", ".join(hex32(a) for a in data[:2]) + (" …" if len(data) > 2 else "")
        elif op in ("INFO", "WARN", "ERR"):
            decoded = str(data)
        rtt = f"{x['rtt'] * 1000:.0f} ms" if x.get("rtt") is not None else ""
        err = x.get("err") or op == "ERR"
        timeout = bool(x.get("err")) and ("imeout" in x["err"] or "zaman" in x["err"].lower())
        st = ("TO" if timeout else "ERR") if err else ("!" if op == "WARN" else ("" if op == "INFO" else "✓"))
        return {"op": ops.get(op, op), "target": target, "key": key, "reg": reg_name, "decoded": decoded,
                "addr": addr_text, "data": data_text, "rtt": rtt, "st": st}

    def _flush_traffic(self):
        buf, self._txn_buf = self._txn_buf, []
        if not buf:
            return
        tree = self.traffic
        at_end = tree.verticalScrollBar().value() >= tree.verticalScrollBar().maximum() - 2
        t = theme.manager().tokens
        mono = theme.mono_font()
        items = [self._traffic_item(x, t, mono) for x in buf]
        tree.addTopLevelItems(items)
        over = tree.topLevelItemCount() - TRAFFIC_ROWS
        for _ in range(max(0, over)):
            tree.takeTopLevelItem(0)
        self._txn_count += len(items)
        if at_end:
            tree.scrollToBottom()
        self._update_traffic_info()

    def _traffic_item(self, x, t, mono):
        op = x["op"]
        d = self.describe_txn(x)
        key = d["key"]
        reg_text = d["reg"] if not d["decoded"] else (f"{d['reg']}: {d['decoded']}" if op == "W" else
                                                      (f"{d['reg']}  {d['decoded']}" if d["reg"] else d["decoded"]))
        target, addr_text, data_text, rtt, st = d["target"], d["addr"], d["data"], d["rtt"], d["st"]
        ops = {op: d["op"]}
        it = QTreeWidgetItem([time.strftime("%H:%M:%S", time.localtime(x["time"])) + f".{int(x['time'] * 1000) % 1000:03d}",
                              x.get("src") or "", ops.get(op, op), target, addr_text, reg_text, data_text, rtt, st])
        for c in (T_TIME, T_TARGET, T_ADDR, T_REG, T_DATA, T_RTT):
            it.setFont(c, mono)
        for c in (T_TIME, T_ADDR, T_RTT):
            it.setForeground(c, QColor(t["muted"]))
        if x.get("src"):
            it.setData(T_SRC, CHIP, source_chip(x["src"], t))
        opf = QFont(mono)
        opf.setBold(True)
        it.setFont(T_OP, opf)
        it.setFont(T_ST, opf)
        if op in ("W", "WB"):
            it.setForeground(T_OP, QColor(t["accent"]))
        elif op in ("R", "RB", "P"):
            it.setForeground(T_OP, QColor(t["op_read"]))
        it.setForeground(T_ST, QColor(t["success"]))
        if x.get("err"):
            for c in (T_OP, T_REG, T_DATA, T_ST):
                it.setForeground(c, QColor(t["danger"]))
            it.setToolTip(T_ST, x["err"])
        elif op == "WARN":
            for c in range(9):
                it.setForeground(c, QColor(t["highlight"]))
        it.setToolTip(T_REG, reg_text)
        it.setData(0, ROLE, key)
        return it

    def _write_text(self, reg, addr, value):
        """REG: FIELD old→new … for a write (what changed against what was known before)."""
        prev = self.last_written.get(addr)
        if prev is None and addr in self.reads:
            prev = self.reads[addr][0]
        if value is None:
            return reg.name
        # a register without fields (a data port such as a FIFO or IMEM_DATA) or one that acts
        # on every write (write-only, pulse / write-1-to-clear bits): each write is an action of
        # its own, so its value is shown, never "no change"
        action = reg.access == "WO" or any(f.kind in ("PULSE", "W1C") for f in reg.fields)
        if not reg.fields:
            if prev is not None and prev != value and not action:
                return f"{reg.name}: {hex32(prev)}→{hex32(value)}"
            return f"{reg.name} ← {hex32(value)}"
        parts = []
        for f in sorted(reg.fields, key=lambda f: -f.lsb):
            new = f.extract(value)
            if prev is None or (action and f.kind in ("PULSE", "W1C", "")):
                if prev is None or new:
                    parts.append(f"{f.name}={new}")
            elif f.extract(prev) != new:
                parts.append(f"{f.name} {f.extract(prev)}→{new}")
        if not parts:
            return f"{reg.name} ← {hex32(value)}" if action else f"{reg.name}: {tr('no change')}"
        more = len(parts) > 4
        return f"{reg.name}: " + ", ".join(parts[:4]) + (" …" if more else "")

    def _traffic_goto(self, item, _col=0):
        key = item.data(0, ROLE) if item else None
        if key:
            self.select_key(tuple(key))
            self.rtabs.show_page(self.reg_card)

    def clear_traffic(self):
        self.traffic.clear()
        self.log.clear()
        self._txn_count = 0
        self.txn_log.clear()
        self._update_traffic_info()

    def _update_traffic_info(self):
        parts = [tr("{0} transactions").format(f"{self._txn_count:,}".replace(",", " ")),
                 tr("{0} queued").format(getattr(self.bus, "pending", 0))]
        self.traffic_info.setText("  ·  ".join(parts))

    def _clients(self):
        if self.service is None:
            return []
        out = []
        held = {getattr(lk.owner, "token", None) for lk in self.arbiter.locks.values()}
        for sess in self.service.sessions.values():
            if getattr(sess, "socket", None) is None:
                continue
            name = sess.ip_name or sess.iface.label(language())
            out.append(name + (" (lock)" if sess.token in held else ""))
        return out

    # ================================================================ board state
    def _set_board(self, state):
        """What is at the other end now: closed | checking | ok | silent."""
        self._board = state
        port = self.port_cb.currentText()
        if state == "closed":
            self.conn_pill.set("● " + tr("Not connected"), "off")
        elif state == "checking":
            self.conn_pill.set("● " + tr("{0} open · checking the board…").format(port), "accent")
        elif state == "ok":
            self.conn_pill.set("● " + tr("Board responding"), "ok")
        else:
            self.conn_pill.set("● " + tr("{0} open · no answer from the board").format(port), "err")
            self.conn_pill.setToolTip(tr("The serial port is open but the hexbus bridge does not answer: "
                                         "check the board power, the bitstream, the cable and the baud rate."))
        if state != "silent":
            self.conn_pill.setToolTip("")
        if state == "ok" and not self._id_checked:
            self._id_checked = True
            self.read_board_id()
        self._show_board_info()

    # ---------------------------------------------------------------- board ID
    ID_NAMES = ("ID", "BOARD_ID", "CHIP_ID", "MAGIC", "SIGNATURE", "IDENT")

    def id_register(self):
        """(label, addr, expected) of the register that identifies the bitstream: the first block of
        the address map with a read-only ID / MAGIC / SIGNATURE register that has a fixed (reset)
        value; None when there is none."""
        for _lo, _hi, _group, ip, _path in self._addr_index:
            for r in ip.registers:
                if r.name.upper() in self.ID_NAMES and r.access == "RO" and r.reset:
                    return f"{ip.name}.{r.name}", ip.address(r), r.reset & 0xFFFFFFFF
        return None

    def read_board_id(self):
        """Read the ID register once after connecting and compare it with the address map: is the
        bitstream on the board the one this project describes?"""
        reg = self.id_register()
        if reg is None or not self.link.connected:
            self.board_id = None
            return
        label, addr, expected = reg
        if self.arbiter.blocker(self, [addr]):
            return
        sim = getattr(self.link, "ser", None)
        if isinstance(sim, hexbus.SimulatedHexbus):
            sim._mem.setdefault(addr, expected)     # the simulated board carries this project's bitstream
        self.board_id = {"label": label, "addr": addr, "expected": expected, "value": None, "err": None}

        def ok(v):
            self.board_id["value"] = v
            if v != expected:
                self._log.emit("WARN", tr("Board ID {0} = 0x{1:08X}, the address map expects 0x{2:08X}: "
                                          "another bitstream on the board?").format(label, v, expected))
            self._show_board_info()

        def err(exc):
            self.board_id["err"] = str(exc)
            self._show_board_info()
        self.bus.run(self._as(tr("Board ID"), lambda: self.link.read(addr)), ok, err)

    def board_id_text(self):
        """(text, state) of the board ID for the connection panel: state ok | err | ''."""
        b = self.board_id
        if b is None:
            return (tr("— (no ID register in the address map)") if self.id_register() is None else "—"), ""
        v = b["value"]
        if b["err"]:
            return f"{b['label']} · {tr('read failed')}", "err"
        if v is None:
            return f"{b['label']} · {tr('reading…')}", ""
        s = f"{v:08X}"
        if v == b["expected"]:
            return f"{b['label']} 0x{s[:4]}_{s[4:]} ✓", "ok"
        e = f"{b['expected']:08X}"
        return f"{b['label']} 0x{s[:4]}_{s[4:]} ✗ ({tr('expected')} 0x{e[:4]}_{e[4:]})", "err"

    # ---------------------------------------------------------------- auto reconnect
    def set_auto_reconnect(self, on):
        self.auto_reconnect = bool(on)
        QSettings().setValue("debug_bridge/auto_reconnect", self.auto_reconnect)
        if not on:
            self.reconnect_timer.stop()
        elif self._lost is not None and not self.link.connected:
            self.reconnect_timer.start()

    def _on_port_lost(self, text):
        self._port_lost = (time.time(), text)
        try:
            baud = int(self.baud_cb.currentText())
        except ValueError:
            baud = 115200
        self._lost = {"port": self.port_cb.currentText(), "baud": baud, "watch": self.poll_timer.isActive(),
                      "tries": 0, "dropped": 0}
        self._update_controls()             # the port went away: show it as disconnected
        if self.auto_reconnect:
            self.reconnect_timer.start()

    def _try_reconnect(self):
        lost = self._lost
        if lost is None or self.link.connected or not self.auto_reconnect:
            self.reconnect_timer.stop()
            return
        if self._reconnecting:
            return
        self._reconnecting = True
        lost["tries"] += 1
        port, baud = lost["port"], lost["baud"]
        link = self.link

        def job():
            if port not in hexbus.list_ports():
                return False                # not back yet
            try:
                link.close()
            except Exception:  # noqa: BLE001  (the old handle of a removed port)
                link.ser = None
            link.open(port, baud)
            return True

        def ok(back):
            self._reconnecting = False
            if not back or self._lost is not lost:
                return
            self._lost = None
            self.reconnect_timer.stop()
            self._log.emit("INFO", tr("Reconnected to {0} @ {1}").format(port, baud))
            self._update_controls()
            if lost["watch"] and self.watch and not self.poll_timer.isActive():
                self.toggle_poll()          # the live watch goes on where it stopped

        def err(_exc):
            self._reconnecting = False      # still away (or busy): the next tick tries again
        self.bus.run(job, ok, err)

    def _show_board_info(self):
        link = self.link
        self._update_status()
        if not link.connected:
            self.conn_info.setText("")
            self.conn_info.hide()
            return
        self.conn_info.show()
        now = time.monotonic()
        seen = self._last_seen()
        parts = []
        rtt = getattr(link, "last_rtt", None)
        if rtt is not None and self._board == "ok":
            parts.append(f"RTT {rtt * 1000:.0f} ms")
        if seen is not None:
            parts.append(tr("last answer {0}").format(_ago(now - seen)))
        elif self._board == "silent":
            parts.append(tr("no answer yet"))
        self.conn_info.setText("  ·  ".join(parts))

    def _update_status(self):
        """The status strip under the traffic: port, protocol, board, bytes, link load, watch,
        clients of the IP interfaces."""
        link, st = self.link, self.st
        on = link.connected
        st["port"].setText(f"{self.port_cb.currentText() or '—'} {self.baud_cb.currentText()} 8N1")
        hb = getattr(link, "hbauto", None)
        st["proto"].setText("hexbus+hbauto" if hb else "hexbus")
        board = {"closed": (tr("closed"), ""), "checking": (tr("checking…"), ""),
                 "ok": (tr("board ✓"), "ok"), "silent": (tr("board: no answer"), "err")}[self._board]
        st["board"].setText(board[0])
        if (st["board"].property("state") or "") != board[1]:
            st["board"].setProperty("state", board[1])
            theme.repolish(st["board"])
        tx, rx = getattr(link, "tx_bytes", 0) or 0, getattr(link, "rx_bytes", 0) or 0
        st["bytes"].setText(f"TX {_kb(tx)} · RX {_kb(rx)}")
        now = time.monotonic()
        if not on:
            self._load_mark, self._load = None, 0.0
        elif self._load_mark is None:
            self._load_mark = (now, tx + rx)
        elif now - self._load_mark[0] >= 0.9:
            t0, n0 = self._load_mark
            try:
                bps = max(1, int(self.baud_cb.currentText())) / 10.0
            except ValueError:
                bps = 11520.0
            self._load = min(100.0, 100.0 * (tx + rx - n0) / (now - t0) / bps)
            self._load_mark = (now, tx + rx)
        st["load"].setText(tr("Link load {0} %").format(f"{self._load:.0f}") if on else tr("Link load —"))
        st["watch"].setText(tr("Watch {0} regs @ {1} ms").format(len(self.watch), self.period_sp.value())
                            if self.poll_timer.isActive() else tr("Watch: off"))
        clients = self._clients()
        st["clients"].setText(tr("Clients: {0}").format(", ".join(clients)) if clients else tr("Clients: none"))
        st["clients"].setVisible(True)

    def _health_tick(self):
        link = self.link
        if not link.connected:
            if self._board != "closed":
                self._set_board("closed")
                self._update_controls()
            return
        now = time.monotonic()
        self.cstats["rx_hist"].append((now, getattr(link, "rx_bytes", 0) or 0))
        seen = self._last_seen()
        fail = getattr(link, "last_fail", None)
        if fail is not None and (seen is None or fail > seen):
            if self._board != "silent":
                self._set_board("silent")
        elif seen is not None and self._board != "ok":
            self._set_board("ok")
        # nothing heard for a while: ask the bridge (only when nobody else is using the link)
        idle = seen is None or now - seen > PING_IDLE_S
        if idle and not self._pinging and self.bus.pending == 0 and not getattr(link, "periodic_active", False) \
                and self._exclusive is None and not self.arbiter.locks:
            self._ping()
        self._show_board_info()
        self._update_traffic_info()

    def _last_seen(self):
        """time.monotonic() of the last answer from the board (None: none yet)."""
        link = self.link
        seen = getattr(link, "last_ok", None)
        rx = getattr(link, "last_rx", None)
        if getattr(link, "periodic_active", False) and rx is not None:
            seen = max(seen or 0, rx)
        return seen

    def _ping(self):
        if not hasattr(self.link, "ping"):        # a link without the bridge ping (simulator, tests)
            self._set_board("ok")
            return
        self._pinging = True

        def ok(_rtt):
            self._pinging = False
            if self.link.connected:
                self._set_board("ok")

        def err(_exc):
            self._pinging = False
            if self.link.connected:
                self._set_board("silent")
        self.bus.run(self._as(tr("Debug Bridge"), self.link.ping), ok, err)

    # ================================================================ log / theme / close
    def _idle_in(self):
        """An idle character ('Z') from the bridge: it is alive and has nothing to send. A run of
        them with nothing else in between is one traffic entry (op "Z", n = how many)."""
        now = time.time()
        last = self.txn_log[-1] if self.txn_log else None
        if last is not None and last["op"] == "Z":
            last["n"] += 1
            last["last"] = now
            for v in self.views.values():
                if hasattr(v, "idle_updated"):
                    v.idle_updated(last)
            return
        self._txn_in({"time": now, "last": now, "src": tr("Bridge"), "op": "Z", "addr": None, "data": None,
                      "n": 1, "rtt": None, "err": None, "quiet": False})

    def _append_log(self, direction, text):
        if direction == "IDLE":
            self._idle_in()
            return
        if direction in ("TX", "RX"):
            self._raw_pending.append(f"{direction} {text}")
            del self._raw_pending[:-40]
        self.log.appendPlainText(f"{time.strftime('%H:%M:%S')}  {direction:<4} {text}")
        if direction in ("WARN", "ERR"):         # notices in the transaction list too, in their place
            self._txn_in({"time": time.time(), "src": "Studio", "op": direction, "addr": None, "data": text,
                          "n": 1, "rtt": None, "err": text if direction == "ERR" else None, "quiet": False})
        if direction == "ERR" and getattr(self.link, "ser", None) is not None and not self.link.connected \
                and self._lost is None:
            self._on_port_lost(text)

    def on_theme(self):
        self.refresh_btn.setIcon(icons.icon("refresh", "text", 16))
        self.more_btn.setIcon(icons.icon("dots", "text", 16))
        if self.link.connected:
            self.conn_btn.setIcon(icons.icon("plug", "danger", 16))
        self.search_ed.addAction(icons.icon("search", "muted", 16), QLineEdit.ActionPosition.LeadingPosition) \
            if not self.search_ed.actions() else self.search_ed.actions()[0].setIcon(icons.icon("search", "muted", 16))
        if self.tree.topLevelItemCount():
            self._fill_tree()
        if self.reg:
            self._fill_fields()

    def shutdown(self):
        for w in list(self.views.values()):
            w.close()
        if self.service is not None:
            self.service.shutdown()
        self.poll_timer.stop()
        self.health_timer.stop()
        self.reconnect_timer.stop()
        self.link.close()
        self.bus.shutdown()
