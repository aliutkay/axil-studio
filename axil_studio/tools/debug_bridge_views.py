"""Detail views of the Debug Bridge, opened from its main page:

* TrafficWindow: every transaction, filtered from a sidebar (source, target block, op / status),
  with the path of the selected one from the client to the register (host PC → UART → FPGA),
  its raw hexbus lines, timing and bit fields. "Expand" on the traffic card.
* ConnectionPanel: the link now (board responding / no response / port lost) with the counters
  behind it. A click on the connection state box.
* ClientsWindow: who uses the link: share of the load, each client with its activity, scope and
  class, the FPGA scan list and the arbitration (locks, rules). "Clients" on the status strip.

They read the page's state (`page.txn_log`, `page.cstats`, `page.service`, `page.arbiter` …) and
refresh themselves; they keep no state of their own that the page needs.
"""

import csv
import time

from PySide6.QtCore import QPoint, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QFontMetrics, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QApplication, QCheckBox, QFileDialog, QFrame, QGridLayout, QHBoxLayout, QHeaderView,
                               QLabel, QLineEdit, QPushButton, QSizePolicy, QSplitter, QStyle, QStyledItemDelegate,
                               QStyleOptionViewItem, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from axil_studio import theme, ui
from axil_studio.core import arbiter as A
from axil_studio.core.model import hex32
from axil_studio.i18n import language, tr

ROLE = Qt.ItemDataRole.UserRole
CHIP = Qt.ItemDataRole.UserRole + 7     # same role as debug_bridge.CHIP
MAX_ROWS = 5000
NO_BLOCK = "\x00"                       # target filter key of link events (no address)


# ==================================================================== helpers
def _ts(t, ms=True):
    s = time.strftime("%H:%M:%S", time.localtime(t))
    return s + f".{int(t * 1000) % 1000:03d}" if ms else s


def _hx(v):
    """0x0005_000C: 32-bit value in two groups."""
    if v is None:
        return ""
    s = f"{v & 0xFFFFFFFF:08X}"
    return f"0x{s[:4]}_{s[4:]}"


def _first_line(text):
    return (text or "").split("\n")[0]


def _op_class(t):
    return {"W": "W", "WB": "W", "R": "R", "RB": "Rn", "P": "SCAN"}.get(t["op"], "LINK")


def _op_text(t):
    op, n = t["op"], t.get("n", 1)
    return {"W": "W", "R": "R", "WB": f"W×{n}", "RB": f"R×{n}", "P": "SCAN", "T": "PING", "Z": "IDLE"}.get(op, "LINK")


def _status(t):
    err = t.get("err")
    if not err and t["op"] != "ERR":
        return "WARN" if t["op"] == "WARN" else "OK"
    return "TO" if err and ("imeout" in err or "zaman" in err.lower()) else "ERR"


def _tok():
    return theme.manager().tokens


def _op_color(cls, tok):
    return {"W": tok["accent"], "R": tok["op_read"], "Rn": tok["op_read"], "SCAN": tok["muted"],
            "LINK": tok["changed"]}[cls]


def _st_color(st, tok):
    return {"OK": tok["success"], "TO": tok["changed"], "WARN": tok["changed"], "ERR": tok["danger"]}[st]


def _chip_colors(src, tok):
    from axil_studio.tools.debug_bridge import source_chip
    _l, fill, ink, edge = source_chip(src, tok)[:4]
    return fill, ink, edge


def _th(text):
    """A small upper-case column / section title."""
    lb = QLabel(text.upper())
    lb.setProperty("th", "true")
    return lb


def _mono(text="", bold=False, color=None):
    lb = QLabel(text)
    f = theme.mono_font()
    f.setBold(bold)
    lb.setFont(f)
    if color:
        lb.setStyleSheet(f"color: {color};")
    lb.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return lb


def _swatch(fill, edge, size=10):
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setPen(QPen(QColor(edge), 1))
    p.setBrush(QColor(fill))
    p.drawRoundedRect(QRectF(0.5, 0.5, size - 1, size - 1), 2, 2)
    p.end()
    return QIcon(pm)


def _clear(layout):
    while layout.count():
        it = layout.takeAt(0)
        w = it.widget()
        if w is not None:
            w.deleteLater()
        elif it.layout() is not None:
            _clear(it.layout())


def _style(tok):
    """Style sheet of the detail views (dense rows, upper-case titles, the design's boxes)."""
    return f"""
    QLabel[th="true"] {{ color: {tok['muted']}; font-size: 10px; font-weight: 600; letter-spacing: 0.4px; }}
    #HLine {{ background: {tok['hover']}; border: none; }}
    #Bar {{ background: {tok['surface']}; border-bottom: 1px solid {tok['border']}; }}
    #Side {{ background: {tok['row']}; border-right: 1px solid {tok['border']}; }}
    #Side QTreeWidget {{ background: transparent; border: none; }}
    #DetHead {{ background: {tok['row']}; border-top: 2px solid {tok['border']}; border-bottom: 1px solid {tok['hover']}; }}
    #DetCol {{ background: {tok['surface']}; border-right: 1px solid {tok['hover']}; border-top: 1px solid {tok['hover']}; }}
    #DetCol[last="true"] {{ border-right: none; }}
    #Box {{ background: {tok['surface']}; border: 1px solid {tok['border']}; border-radius: 4px; }}
    #BoxHead {{ border-bottom: 1px solid {tok['hover']}; }}
    #Foot {{ background: {tok['row']}; border-top: 1px solid {tok['hover']}; }}
    QPushButton[chip="true"] {{ font-family: "{theme.mono_family()}"; font-size: 11px; padding: 1px 6px;
        border-radius: 3px; background: transparent; min-height: 0; }}
    """


class _Window(QWidget):
    """A top-level window of the page (closes with it)."""

    def __init__(self, page, title, size):
        super().__init__(page, Qt.WindowType.Window)
        self.page = page
        self.setObjectName("Page")
        self.setWindowTitle(title)
        self.resize(*size)
        self.setStyleSheet(_style(_tok()))
        theme.manager().changed.connect(self._retheme)

    def _retheme(self, *_):
        self.setStyleSheet(_style(_tok()))


def _dense_tree(headers, chip_cols=()):
    from axil_studio.tools.debug_bridge import _ChipDelegate
    t = QTreeWidget()
    t.setHeaderLabels([h.upper() for h in headers])
    t.setRootIsDecorated(False)
    t.setUniformRowHeights(True)
    for c in chip_cols:
        t.setItemDelegateForColumn(c, _ChipDelegate(t))
    return t


class _PathDelegate(QStyledItemDelegate):
    """Target block cell: the parents faint, the block itself bold."""

    def paint(self, p, option, index):
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        text = opt.text
        opt.text = ""
        w = opt.widget
        style = w.style() if w else QApplication.style()
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, opt, p, w)
        r = style.subElementRect(QStyle.SubElement.SE_ItemViewItemText, opt, w)
        parts = text.split(" / ")
        head = "/".join(parts[:-1]) + ("/" if len(parts) > 1 else "")
        p.save()
        f = QFont(opt.font)
        p.setFont(f)
        fm = QFontMetrics(f)
        x = r.left() + 2
        if head:
            p.setPen(QColor(_tok()["faint"]))
            head_e = fm.elidedText(head, Qt.TextElideMode.ElideLeft, max(10, r.width() // 2))
            p.drawText(x, r.top(), r.width(), r.height(), int(Qt.AlignmentFlag.AlignVCenter), head_e)
            x += fm.horizontalAdvance(head_e)
        b = QFont(f)
        b.setBold(True)
        p.setFont(b)
        p.setPen(QColor(_tok()["text"]))
        p.drawText(x, r.top(), max(4, r.right() - x), r.height(), int(Qt.AlignmentFlag.AlignVCenter),
                   QFontMetrics(b).elidedText(parts[-1], Qt.TextElideMode.ElideRight, max(4, r.right() - x)))
        p.restore()


# ==================================================================== transaction path
class _PathView(QWidget):
    """Client → queue → port → hexbus bridge → blocks → register, under the zones HOST PC · UART ·
    FPGA · AXI-Lite; the request above each link, the response under it."""

    ZONE = 18
    BOX = 48

    def __init__(self):
        super().__init__()
        self.nodes = []          # (kind, title, name, sub, (fill, ink, edge))
        self.links = []          # (request, response, response style: ok | fail | lost | none)
        self.setFixedHeight(self.ZONE + 6 + self.BOX + 4)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set(self, nodes, links):
        self.nodes, self.links = nodes, links
        self.update()

    def _cols(self):
        """x ranges of the nodes and of the links between them."""
        w = self.width() - 1
        weights = []
        for k in range(len(self.nodes)):
            weights.append(1.2)
            if k < len(self.nodes) - 1:
                weights.append(1.4 if k == 2 else 0.6)
        tot = sum(weights) or 1
        xs, x = [], 0.0
        for wt in weights:
            xs.append((x, x + w * wt / tot))
            x += w * wt / tot
        return xs

    def paintEvent(self, _ev):
        if not self.nodes:
            return
        tok = _tok()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        cols = self._cols()
        small = QFont(self.font())
        small.setPixelSize(10)
        small.setBold(True)
        mono = theme.mono_font()
        mono.setPixelSize(10)
        # zones: host PC (client, queue, port) · UART (port → bridge) · FPGA
        zones = [("HOST PC", 0, 4, tok["blk_ext_t"], tok["blk_ext_b"], Qt.PenStyle.SolidLine),
                 ("UART", 5, 5, tok["blk_ext_t"], tok["blk_ext_b"], Qt.PenStyle.DotLine),
                 ("FPGA · AXI-Lite", 6, len(cols) - 1, tok["blk_master_t"], tok["blk_master_b"], Qt.PenStyle.SolidLine)]
        p.setFont(small)
        for label, a, b, ink, edge, style in zones:
            if a >= len(cols):
                continue
            x0, x1 = cols[a][0], cols[min(b, len(cols) - 1)][1]
            p.setPen(QColor(ink))
            align = Qt.AlignmentFlag.AlignHCenter if label == "UART" else Qt.AlignmentFlag.AlignLeft
            p.drawText(QRectF(x0 + 2, 0, x1 - x0 - 4, self.ZONE - 3), align | Qt.AlignmentFlag.AlignVCenter, label)
            p.setPen(QPen(QColor(edge), 2, style))
            p.drawLine(int(x0) + 2, self.ZONE - 1, int(x1) - 2, self.ZONE - 1)
        top = self.ZONE + 6
        big = QFont(self.font())
        big.setPixelSize(12)
        big.setBold(True)
        for k, (kind, title, name, sub, colors) in enumerate(self.nodes):
            x0, x1 = cols[2 * k]
            r = QRectF(x0 + 1, top, x1 - x0 - 2, self.BOX)
            fill, ink, edge = colors
            p.setPen(QPen(QColor(edge), 2 if kind == "REG" else 1))
            p.setBrush(QColor(fill))
            p.drawRoundedRect(r, 5, 5)
            inner = r.adjusted(8, 4, -6, -4)
            w = int(inner.width())
            p.setPen(QColor(ink))
            p.setFont(small)
            p.drawText(QRectF(inner.left(), inner.top(), inner.width(), 12), Qt.AlignmentFlag.AlignLeft,
                       QFontMetrics(small).elidedText(title, Qt.TextElideMode.ElideRight, w))
            p.setFont(big)
            p.drawText(QRectF(inner.left(), inner.top() + 12, inner.width(), 16), Qt.AlignmentFlag.AlignLeft,
                       QFontMetrics(big).elidedText(name, Qt.TextElideMode.ElideRight, w))
            p.setFont(mono)
            p.drawText(QRectF(inner.left(), inner.top() + 28, inner.width(), 12), Qt.AlignmentFlag.AlignLeft,
                       QFontMetrics(mono).elidedText(sub, Qt.TextElideMode.ElideRight, w))
        p.setFont(mono)
        fmm = QFontMetrics(mono)
        mid = top + self.BOX / 2
        for k, (req, res, kind) in enumerate(self.links):
            x0, x1 = cols[2 * k + 1]
            x0, x1 = x0 + 3, x1 - 3
            w = int(x1 - x0)
            p.setPen(QColor(tok["accent"]))
            p.drawText(QRectF(x0, mid - 19, x1 - x0, 12), Qt.AlignmentFlag.AlignCenter,
                       fmm.elidedText(req, Qt.TextElideMode.ElideRight, w))
            p.setPen(QPen(QColor(tok["accent"]), 2))
            y = int(mid - 4)
            p.drawLine(int(x0), y, int(x1) - 2, y)
            p.drawLine(int(x1) - 2, y, int(x1) - 7, y - 3)
            p.drawLine(int(x1) - 2, y, int(x1) - 7, y + 3)
            color = {"ok": tok["changed"], "fail": tok["danger"], "lost": tok["danger"], "none": tok["bit_off"]}[kind]
            style = Qt.PenStyle.SolidLine if kind in ("ok", "fail") else Qt.PenStyle.DashLine
            p.setPen(QPen(QColor(color), 2, style))
            y = int(mid + 4)
            p.drawLine(int(x0) + 2, y, int(x1), y)
            if kind in ("ok", "fail"):
                p.drawLine(int(x0) + 2, y, int(x0) + 7, y - 3)
                p.drawLine(int(x0) + 2, y, int(x0) + 7, y + 3)
            p.setPen(QColor(tok["danger"] if kind in ("fail", "lost") else tok["changed"]))
            p.drawText(QRectF(x0, mid + 8, x1 - x0, 12), Qt.AlignmentFlag.AlignCenter,
                       fmm.elidedText(res, Qt.TextElideMode.ElideRight, w))
        p.end()


class _Strip(QWidget):
    """A horizontal bar made of coloured parts (weights)."""

    def __init__(self, height, frame=False):
        super().__init__()
        self.parts = []          # (weight, colour)
        self.total = None        # None: the parts fill the bar
        self.frame = frame
        self.setFixedHeight(height)

    def set(self, parts, total=None):
        self.parts, self.total = parts, total
        self.update()

    def paintEvent(self, _ev):
        tok = _tok()
        p = QPainter(self)
        r = self.rect().adjusted(0, 0, -1, -1)
        p.fillRect(r, QColor(tok["row"] if self.frame else tok["surface2"]))
        tot = self.total or sum(w for w, _c in self.parts)
        x = 0.0
        if tot > 0:
            for w, c in self.parts:
                dx = r.width() * w / tot
                p.fillRect(QRectF(x, 0, dx, r.height() + 1), QColor(c))
                x += dx
        if self.frame:
            p.setPen(QColor(tok["border"]))
            p.drawRect(r)
        p.end()


# ==================================================================== traffic
class TrafficWindow(_Window):
    KEYS = ("W", "R", "Rn", "SCAN", "OK", "TO", "ERR", "LINK")
    STS = ("OK", "TO", "ERR")
    C_NO, C_TIME, C_DT, C_SRC, C_OP, C_TGT, C_ADDR, C_REG, C_DATA, C_DEC, C_RTT, C_ST = range(12)

    def __init__(self, page):
        super().__init__(page, tr("Debug Bridge – traffic"), (1440, 900))
        from axil_studio.tools.debug_bridge import _ChipDelegate
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        # ---- toolbar
        bar = QFrame()
        bar.setObjectName("Bar")
        bl = QHBoxLayout(bar)
        bl.setContentsMargins(10, 5, 10, 5)
        bl.setSpacing(6)
        title = QLabel(tr("Traffic"))
        title.setStyleSheet("font-weight: 700; font-size: 14px;")
        bl.addWidget(title)
        bl.addSpacing(8)
        self.pause_btn = QPushButton("❚❚ " + tr("Pause"))
        self.pause_btn.setCheckable(True)
        self.pause_btn.toggled.connect(self._pause)
        bl.addWidget(self.pause_btn)
        bl.addWidget(ui.button(tr("Clear"), None, None, self.clear))
        bl.addWidget(ui.button(tr("Export CSV…"), None, None, self.export_csv))
        sep = QFrame()
        sep.setObjectName("ActionSep")
        bl.addWidget(sep)
        self.bg_chk = QCheckBox(tr("Background reads"))
        self.bg_chk.setChecked(page.bg_chk.isChecked())
        self.bg_chk.toggled.connect(self.refill)
        self.merge_chk = QCheckBox(tr("Merge request + response"))
        self.merge_chk.setChecked(True)
        self.merge_chk.setToolTip(tr("One row per transaction. Off: the request (→, when it went out) "
                                     "and the response (←, when it came back) on rows of their own."))
        self.merge_chk.toggled.connect(self.refill)
        self.raw_chk = QCheckBox(tr("Raw hexbus"))
        self.raw_chk.setChecked(True)
        self.raw_chk.toggled.connect(lambda *_: self._show(self.tree.currentItem()))
        self.idle_chk = QCheckBox(tr("Idle Z"))
        self.idle_chk.setToolTip(tr("The idle characters ('Z') the bridge sends while it has nothing to say: "
                                    "it is alive. A run of them is one row."))
        self.idle_chk.toggled.connect(self.refill)
        self.auto_chk = QCheckBox(tr("Auto-scroll"))
        self.auto_chk.setChecked(True)
        for w in (self.bg_chk, self.merge_chk, self.raw_chk, self.idle_chk, self.auto_chk):
            bl.addSpacing(6)
            bl.addWidget(w)
        bl.addStretch(1)
        self.find_ed = QLineEdit()
        self.find_ed.setPlaceholderText(tr("address / register / data"))
        self.find_ed.setClearButtonEnabled(True)
        self.find_ed.setFixedWidth(260)
        self.find_ed.textChanged.connect(self.refill)
        bl.addWidget(self.find_ed)
        self.count = _mono(color=_tok()["muted"])
        bl.addWidget(self.count)
        lay.addWidget(bar)

        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        lay.addLayout(body, 1)

        # ---- filter sidebar: source · target block · op / status
        side = QFrame()
        side.setObjectName("Side")
        side.setFixedWidth(240)
        sl = QVBoxLayout(side)
        sl.setContentsMargins(0, 8, 0, 10)
        sl.setSpacing(2)
        for text, attr, stretch in ((tr("Source"), "src_tree", 2), (tr("Target block"), "blk_tree", 3)):
            h = _th(text)
            h.setContentsMargins(10, 4 if attr == "src_tree" else 10, 10, 2)
            sl.addWidget(h)
            t = QTreeWidget()
            t.setProperty("plainRows", True)
            t.setHeaderHidden(True)
            t.setColumnCount(2)
            t.setRootIsDecorated(False)
            t.setIndentation(12 if attr == "blk_tree" else 0)
            t.header().setStretchLastSection(False)
            t.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
            t.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
            setattr(self, attr, t)
            sl.addWidget(t, stretch)
        self.src_tree.currentItemChanged.connect(lambda *_: self.refill())
        self.blk_tree.setItemDelegateForColumn(0, _ChipDelegate(self.blk_tree))
        self.blk_tree.itemChanged.connect(self._block_checked)
        h = _th(tr("Op / status"))
        h.setContentsMargins(10, 10, 10, 4)
        sl.addWidget(h)
        grid = QGridLayout()
        grid.setContentsMargins(10, 0, 10, 0)
        grid.setSpacing(4)
        self.toggles = {}
        for i, key in enumerate(self.KEYS):
            b = QPushButton(key)
            b.setProperty("chip", "true")
            b.setCheckable(True)
            b.setChecked(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setToolTip(tr("Show / hide"))
            b.toggled.connect(lambda on, b=b: self._toggle_style(b))
            b.toggled.connect(self.refill)
            self.toggles[key] = b
            grid.addWidget(b, i // 4, i % 4)
        sl.addLayout(grid)
        body.addWidget(side)

        # ---- table + detail
        split = QSplitter(Qt.Orientation.Vertical)
        split.setChildrenCollapsible(False)
        self.tree = _dense_tree(["#", tr("Time"), "Δt ms", tr("Source"), tr("Op"), tr("Target block"), tr("Address"),
                                 tr("Reg.field"), tr("Data"), tr("Decoded"), "RTT", "St"], (self.C_SRC,))
        self.tree.setProperty("plainRows", True)
        self.tree.setItemDelegateForColumn(self.C_TGT, _PathDelegate(self.tree))
        hdr = self.tree.header()
        hdr.setStretchLastSection(False)
        for c, w in enumerate((48, 108, 56, 150, 52, 220, 100, 150, 110, 260, 48, 40)):
            self.tree.setColumnWidth(c, w)
        hdr.setSectionResizeMode(self.C_DEC, QHeaderView.ResizeMode.Stretch)
        self.tree.currentItemChanged.connect(lambda it, _p: self._show(it))
        self.tree.itemDoubleClicked.connect(self._goto)
        split.addWidget(self.tree)
        split.addWidget(self._build_detail())
        split.setStretchFactor(0, 1)
        split.setSizes([500, 350])
        body.addWidget(split, 1)

        self._buf = []
        self._held = 0
        self._sources = {}           # source -> its row in the sidebar
        self._blocks_off = set()     # target paths that are hidden
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(100)
        self._timer.timeout.connect(self._flush)
        for b in self.toggles.values():
            self._toggle_style(b)
        self._fill_sources()
        self._fill_blocks()
        self.refill()
        self._show(self.tree.currentItem())

    # ---------------------------------------------------------------- detail
    def _build_detail(self):
        det = QWidget()
        dl = QVBoxLayout(det)
        dl.setContentsMargins(0, 0, 0, 0)
        dl.setSpacing(0)
        head = QFrame()
        head.setObjectName("DetHead")
        hl = QHBoxLayout(head)
        hl.setContentsMargins(12, 6, 12, 6)
        hl.setSpacing(10)
        self.h_no = _mono(bold=True)
        self.h_op = _mono(bold=True)
        self.h_reg = _mono(bold=True)
        self.h_addr = _mono()
        self.h_src = QLabel("")
        self.h_time = _mono()
        self.h_st = QLabel("")
        for w in (self.h_no, self.h_op, self.h_reg, self.h_addr, self.h_src):
            hl.addWidget(w)
        hl.addStretch(1)
        hl.addWidget(self.h_time)
        hl.addWidget(self.h_st)
        dl.addWidget(head)
        pw = QWidget()
        pl = QVBoxLayout(pw)
        pl.setContentsMargins(12, 10, 12, 8)
        pl.setSpacing(6)
        self.path = _PathView()
        pl.addWidget(self.path)
        self.no_path = _mono(tr("Link event · no bus transaction"))
        pl.addWidget(self.no_path)
        self.legend = QLabel("")
        pl.addWidget(self.legend)
        dl.addWidget(pw)
        row = QHBoxLayout()
        row.setSpacing(0)

        def col(stretch, last=False):
            c = QFrame()
            c.setObjectName("DetCol")
            if last:
                c.setProperty("last", "true")
            cl = QVBoxLayout(c)
            cl.setContentsMargins(12, 8, 12, 8)
            cl.setSpacing(4)
            row.addWidget(c, stretch)
            return cl
        l1 = col(10)
        self.raw_head = _th(tr("Raw hexbus"))
        l1.addWidget(self.raw_head)
        self.d_tx = _mono()
        self.d_rx = _mono()
        for w in (self.d_tx, self.d_rx):
            w.setWordWrap(True)
            w.setTextFormat(Qt.TextFormat.RichText)
            l1.addWidget(w)
        l1.addStretch(1)
        l2 = col(8)
        l2.addWidget(_th(tr("Timing")))
        self.tbar = _Strip(12)
        l2.addWidget(self.tbar)
        self.tgrid = QGridLayout()
        self.tgrid.setHorizontalSpacing(10)
        self.tgrid.setVerticalSpacing(1)
        self.t_vals = []
        for r, k in enumerate((tr("queue"), tr("UART TX+RX"), tr("USB + bridge + AXI"), "RTT")):
            self.tgrid.addWidget(_mono(k), r, 0)
            v = _mono(bold=(k == "RTT"))
            self.tgrid.addWidget(v, r, 1)
            self.t_vals.append(v)
        self.tgrid.setColumnStretch(1, 1)
        l2.addLayout(self.tgrid)
        l2.addStretch(1)
        l3 = col(12, last=True)
        self.f_head = _th(tr("Fields"))
        l3.addWidget(self.f_head)
        self.d_fields = QTreeWidget()
        self.d_fields.setHeaderHidden(True)
        self.d_fields.setColumnCount(4)
        self.d_fields.setRootIsDecorated(False)
        self.d_fields.setFrameShape(QFrame.Shape.NoFrame)
        for c, w in enumerate((100, 50, 90)):
            self.d_fields.setColumnWidth(c, w)
        l3.addWidget(self.d_fields, 1)
        holder = QWidget()
        holder.setLayout(row)
        holder.setMinimumHeight(140)
        dl.addWidget(holder, 1)
        return det

    # ---------------------------------------------------------------- sidebar
    def _toggle_style(self, b):
        tok = _tok()
        key = b.text()
        c = _st_color(key, tok) if key in self.STS else _op_color(key, tok)
        if b.isChecked():
            b.setStyleSheet(f"color: {c}; border: 1px solid {c};")
        else:
            b.setStyleSheet(f"color: {tok['bit_off']}; border: 1px dashed {tok['border']};")

    def _fill_sources(self):
        tok = _tok()
        counts = {}
        for t in self.page.txn_log:
            s = t.get("src") or ""
            counts[s] = counts.get(s, 0) + 1
        cur = self.src_tree.currentItem().data(0, ROLE) if self.src_tree.currentItem() else ""
        self.src_tree.blockSignals(True)
        self.src_tree.clear()
        self._sources = {}
        top = QTreeWidgetItem([tr("All"), str(len(self.page.txn_log))])
        top.setData(0, ROLE, "")
        top.setIcon(0, _swatch(tok["surface"], tok["faint"]))
        self.src_tree.addTopLevelItem(top)
        for s in sorted(c for c in counts if c):
            fill, ink, edge = _chip_colors(s, tok)
            it = QTreeWidgetItem([s, str(counts[s])])
            it.setData(0, ROLE, s)
            it.setIcon(0, _swatch(fill, edge if edge != fill else ink))
            self.src_tree.addTopLevelItem(it)
            self._sources[s] = it
        for i in range(self.src_tree.topLevelItemCount()):
            it = self.src_tree.topLevelItem(i)
            it.setFont(1, theme.mono_font())
            it.setForeground(1, QColor(tok["muted"]))
            if it.data(0, ROLE) == cur:
                self.src_tree.setCurrentItem(it)
        if self.src_tree.currentItem() is None:
            self.src_tree.setCurrentItem(top)
        self.src_tree.blockSignals(False)

    def _fill_blocks(self):
        """The target blocks as a tree, with their tag, a check box and the number of transactions."""
        from axil_studio.tools.debug_bridge import block_tag
        page, tok = self.page, _tok()
        proj = page.ctx.project
        counts = {}
        for t in page.txn_log:
            d = page.describe_txn(t)
            k = d["target"] if t.get("addr") is not None else NO_BLOCK
            counts[k] = counts.get(k, 0) + 1
        self.blk_tree.blockSignals(True)
        self.blk_tree.clear()
        items = {}
        mono = theme.mono_font()
        for path in sorted({tuple(p) for _lo, _hi, _g, _ip, p in page._addr_index}):
            for depth in range(1, len(path) + 1):
                sub = path[:depth]
                if sub in items:
                    continue
                name = sub[-1]
                inst = proj.get_instance(name) if proj else None
                kind = ("SEQ" if inst.sequencer else "SUB") if inst is not None and inst.bridge else \
                    ("IP" if inst is not None else "EXT")
                key = " / ".join(sub)
                n = sum(v for k, v in counts.items() if k == key or k.startswith(key + " / "))
                it = QTreeWidgetItem([name, str(n) if n else ""])
                it.setData(0, ROLE, key)
                it.setData(0, CHIP, block_tag(kind, tok))
                it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                it.setCheckState(0, Qt.CheckState.Unchecked if key in self._blocks_off else Qt.CheckState.Checked)
                it.setFont(0, mono)
                it.setFont(1, mono)
                it.setForeground(1, QColor(tok["muted"]))
                parent = items.get(sub[:-1])
                if parent is not None:
                    parent.addChild(it)
                else:
                    self.blk_tree.addTopLevelItem(it)
                items[sub] = it
        it = QTreeWidgetItem([tr("link events"), str(counts.get(NO_BLOCK, "")) or ""])
        it.setData(0, ROLE, NO_BLOCK)
        it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
        it.setCheckState(0, Qt.CheckState.Unchecked if NO_BLOCK in self._blocks_off else Qt.CheckState.Checked)
        it.setForeground(0, QColor(tok["muted"]))
        it.setFont(1, mono)
        self.blk_tree.addTopLevelItem(it)
        self.blk_tree.expandAll()
        self.blk_tree.blockSignals(False)

    def _block_checked(self, it, _col):
        key = it.data(0, ROLE)
        if it.checkState(0) == Qt.CheckState.Checked:
            self._blocks_off.discard(key)
        else:
            self._blocks_off.add(key)
        self.refill()

    # ---------------------------------------------------------------- filter
    def match(self, t):
        if t["op"] == "Z" and not self.idle_chk.isChecked():
            return False
        if t.get("quiet") and not self.bg_chk.isChecked():
            return False
        cur = self.src_tree.currentItem()
        src = cur.data(0, ROLE) if cur else ""
        if src and t.get("src") != src:
            return False
        st = _status(t)
        if not self.toggles[_op_class(t)].isChecked():
            return False
        if st in self.STS and not self.toggles[st].isChecked():
            return False
        d = self.page.describe_txn(t)
        if self._blocks_off:
            key = d["target"] if t.get("addr") is not None else NO_BLOCK
            if key in self._blocks_off:
                return False
        q = self.find_ed.text().strip().lower()
        if q:
            hay = " ".join((d["addr"], d["reg"], d["data"], d["decoded"], d["target"],
                            _hx(t.get("addr")))).lower()
            if q not in hay and q.replace("_", "") not in hay.replace("_", ""):
                return False
        return True

    # ---------------------------------------------------------------- rows
    def _item(self, t, tok, mono, bold, alt, part=None):
        """The row of a transaction; part "req" / "res": only its request / its response."""
        d = self.page.describe_txn(t)
        dt = t.get("dt")
        st = _status(t)
        data = t.get("data")
        data_text = _hx(data) if t["op"] in ("R", "W") and data is not None else d["data"]
        decoded = d["decoded"]
        when = t["time"]
        if t["op"] == "Z":
            n = t.get("n", 1)
            data_text = f"Z ×{n}"
            decoded = tr("bridge idle · alive") + (f" · {tr('until')} {_ts(t.get('last', when))}" if n > 1 else "")
        rtt = "" if t.get("rtt") is None else f"{t['rtt'] * 1000:.0f}"
        op = _op_text(t)
        st_text = "!" if st == "WARN" else st
        if part == "req":           # what went out, when it went out
            when = t["time"] - (t.get("rtt") or 0)
            op = "→ " + op
            if t["op"] not in ("W", "WB", "P"):
                data_text = ""
            decoded = decoded if t["op"] in ("W", "WB") else ""
            rtt = st_text = ""
        elif part == "res":         # what came back
            op = "← " + op
            dt = None
            if t["op"] in ("W", "WB"):
                data_text = "K" if st == "OK" else ""
                decoded = ""
        it = QTreeWidgetItem([str(t["seq"]), _ts(when), "" if dt is None else f"{dt * 1000:.0f}",
                              t.get("src") or "", op, d["target"], _hx(t.get("addr")), d["reg"], data_text,
                              decoded, rtt, st_text])
        for c in range(12):
            if c != self.C_SRC:
                it.setFont(c, mono)
        for c in (self.C_NO, self.C_DT, self.C_RTT):
            it.setTextAlignment(c, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        for c, k in ((self.C_NO, "faint"), (self.C_DT, "faint"), (self.C_TIME, "muted"), (self.C_RTT, "muted"),
                     (self.C_ADDR, "blk_ext_t"), (self.C_DEC, "blk_ext_t")):
            it.setForeground(c, QColor(tok[k]))
        if t.get("src"):
            from axil_studio.tools.debug_bridge import source_chip
            it.setData(self.C_SRC, CHIP, source_chip(t["src"], tok))
        it.setFont(self.C_OP, bold)
        it.setForeground(self.C_OP, QColor(_op_color(_op_class(t), tok)))
        it.setFont(self.C_ST, bold)
        it.setForeground(self.C_ST, QColor(_st_color(st, tok)))
        bg = QColor(tok["row_err"]) if st == "ERR" else QColor(tok["row_to"]) if st in ("TO", "WARN") else alt
        if bg is not None:
            for c in range(12):
                it.setBackground(c, bg)
        if st != "OK":
            it.setToolTip(self.C_ST, t.get("err") or str(t.get("data") or ""))
        it.setToolTip(self.C_DEC, decoded)
        it.setData(0, ROLE, t)
        return it

    def _split(self, t):
        """Request and response on rows of their own (only bus transactions that had an answer)."""
        return not self.merge_chk.isChecked() and t["op"] in ("R", "W", "RB", "WB", "T")

    def _items(self, txns):
        tok = _tok()
        mono = theme.mono_font()
        bold = theme.mono_font()
        bold.setBold(True)
        alt = QColor(tok["row"])
        n0 = self.tree.topLevelItemCount()
        out = []
        for t in txns:
            for part in (("req", "res") if self._split(t) else (None,)):
                out.append(self._item(t, tok, mono, bold, alt if (n0 + len(out)) % 2 else None, part))
        return out

    def idle_updated(self, t):
        """One more idle character in the run `t`: update its row (the last ones)."""
        if self.pause_btn.isChecked() or not self.match(t):
            return
        n = self.tree.topLevelItemCount()
        for i in range(n - 1, max(-1, n - 4), -1):
            it = self.tree.topLevelItem(i)
            x = it.data(0, ROLE)
            if x is not None and x.get("seq") == t["seq"]:
                fresh = self._item(t, _tok(), theme.mono_font(), theme.mono_font(), None)
                for c in (self.C_DATA, self.C_DEC):
                    it.setText(c, fresh.text(c))
                if self.tree.currentItem() is it:
                    self._show(it)
                return

    def refill(self, *_):
        self.tree.clear()
        rows = [t for t in self.page.txn_log if self.match(t)][-MAX_ROWS:]
        self.tree.addTopLevelItems(self._items(rows))
        if self.auto_chk.isChecked() and self.tree.topLevelItemCount():
            self.tree.scrollToBottom()
            self.tree.setCurrentItem(self.tree.topLevelItem(self.tree.topLevelItemCount() - 1))
        self._update_info()

    def txn_added(self, t):
        if self.pause_btn.isChecked():
            self._held += 1
            self._update_info()
            return
        self._buf.append(t)
        if not self._timer.isActive():
            self._timer.start()

    def _flush(self):
        buf, self._buf = self._buf, []
        if any(t.get("src") and t["src"] not in self._sources for t in buf):
            self._fill_sources()
        items = self._items([t for t in buf if self.match(t)])
        if items:
            self.tree.addTopLevelItems(items)
            for _ in range(max(0, self.tree.topLevelItemCount() - MAX_ROWS)):
                self.tree.takeTopLevelItem(0)
            if self.auto_chk.isChecked():
                self.tree.scrollToBottom()
        self._update_info()

    def _update_info(self):
        text = f"{self.tree.topLevelItemCount():,} / {len(self.page.txn_log):,}".replace(",", " ")
        if self.pause_btn.isChecked():
            text += "  ·  " + tr("paused · {0} new").format(self._held)
        self.count.setText(text)

    def _pause(self, on):
        self.pause_btn.setText(("▶ " + tr("Resume")) if on else ("❚❚ " + tr("Pause")))
        if not on:
            self._held = 0
            self._fill_sources()
            self._fill_blocks()
            self.refill()
        self._update_info()

    def clear(self):
        self.page.clear_traffic()
        self._fill_sources()
        self._fill_blocks()
        self.refill()

    def export_csv(self):
        path, _ = QFileDialog.getSaveFileName(self, tr("Export CSV…"), "traffic.csv", "CSV (*.csv)")
        if not path:
            return
        with open(path, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["seq", "time", "dt_ms", "source", "op", "target", "address", "register", "data",
                        "decoded", "queue_ms", "rtt_ms", "tx_bytes", "rx_bytes", "status", "error"])
            for t in self.page.txn_log:
                if not self.match(t):
                    continue
                d = self.page.describe_txn(t)
                w.writerow([t["seq"], _ts(t["time"]), "" if t.get("dt") is None else f"{t['dt'] * 1000:.3f}",
                            t.get("src") or "", _op_text(t), d["target"], d["addr"], d["reg"], d["data"],
                            d["decoded"], "" if t.get("queue") is None else f"{t['queue'] * 1000:.2f}",
                            "" if t.get("rtt") is None else f"{t['rtt'] * 1000:.1f}", t.get("tx_n", ""),
                            t.get("rx_n", ""), _status(t), t.get("err") or ""])

    def _retheme(self, *_):
        super()._retheme()
        for b in self.toggles.values():
            self._toggle_style(b)
        self._fill_sources()
        self._fill_blocks()
        self.refill()

    # ---------------------------------------------------------------- detail
    def _goto(self, it, _col=0):
        t = it.data(0, ROLE) if it else None
        d = self.page.describe_txn(t) if t else None
        if d and d["key"]:
            self.page.select_key(tuple(d["key"]))
            self.page.rtabs.show_page(self.page.reg_card)
            self.page.window().raise_()
            self.page.window().activateWindow()

    def path_of(self, t):
        """Nodes and links of a transaction from its client to the register."""
        from axil_studio.tools.debug_bridge import block_tag
        page, tok = self.page, _tok()
        d = page.describe_txn(t)
        op, st = t["op"], _status(t)
        src = t.get("src") or "?"
        fill, ink, edge = _chip_colors(src, tok)
        client_sub = "hbauto scan" if op == "P" else (tr("IP interface") if "·" in src else "Debug Bridge")
        host = (tok["blk_ext"], tok["blk_ext_t"], tok["blk_ext_b"])
        nodes = [("CLIENT", "CLIENT", src.split("·")[-1].strip(), client_sub, (fill, ink, edge)),
                 ("HOST", "HOST", tr("Queue"), "Debug Bridge", host),
                 ("HOST", "HOST", page.port_cb.currentText() or "—", f"{page.baud_cb.currentText()} 8N1", host),
                 ("BRIDGE", "BRIDGE", "hexbus", "UART → AXI-Lite",
                  (tok["blk_master"], tok["blk_master_t"], tok["blk_master_b"]))]
        hit = page._where(t["addr"]) if t.get("addr") is not None else None
        proj = page.ctx.project
        if hit:
            _g, ip, path = hit
            for name in path:
                inst = proj.get_instance(name) if proj else None
                if inst is not None and inst.bridge:
                    kind = "SEQ" if inst.sequencer else "SUB"
                    _l, f2, i2, e2 = block_tag(kind, tok)[:4]
                    nodes.append((kind, "SEQ · XBAR" if kind == "SEQ" else "SUBSYSTEM", name, "crossbar", (f2, i2, e2)))
                else:
                    _l, f2, i2, e2 = block_tag("IP" if inst is not None else "EXT", tok)[:4]
                    sub = (ip.ref or ip.source or "") if name == path[-1] else ""
                    nodes.append(("IP", "IP", name, sub, (f2, i2, e2)))
        if t.get("addr") is not None and op != "T":
            nodes.append(("REG", tr("REGISTER"), d["reg"].replace(" …", "") or _hx(t["addr"]), _hx(t["addr"]),
                          (tok["surface"], tok["accent"], tok["accent"])))
        raw = t.get("raw") or []
        tx = next((ln[3:] for ln in raw if ln.startswith("TX ")), "")
        rx = next((ln[3:] for ln in raw if ln.startswith("RX ")), "")
        is_w = op in ("W", "WB")
        data = t.get("data")
        if op == "R" and data is not None:
            axi_ok = f"RDATA 0x{data:X}"
        elif op == "RB":
            axi_ok = f"RDATA ×{t.get('n', 1)}"
        else:
            axi_ok = "BRESP OKAY"
        axi_req = ("AW+W" if is_w else "AR") + (f" ×{t.get('n', 1)}" if op in ("RB", "WB") else "")
        axi_err = ("BRESP" if is_w else "RRESP") + " SLVERR"
        links = []
        for k in range(len(nodes) - 1):
            last = k == len(nodes) - 2
            if st == "TO":
                kind = "lost" if k == 2 else "none"
            elif st == "ERR":
                kind = "fail" if last else "ok"
            else:
                kind = "ok"
            if k == 0:
                links.append(("subscribe" if op == "P" else "enqueue", tr("result") if st == "OK" else st, kind))
            elif k == 1:
                links.append(("", "", kind))
            elif k == 2:
                links.append((tx or ("T" if op == "T" else ""), rx or (tr("nothing") if st == "TO" else ""), kind))
            else:
                links.append((axi_req, axi_err if (st == "ERR" and last) else ("" if st == "TO" else axi_ok), kind))
        return nodes, links

    def _show(self, it):
        t = it.data(0, ROLE) if it else None
        tok = _tok()
        self.d_fields.clear()
        for r in range(4):
            self.tgrid.itemAtPosition(r, 0).widget().setStyleSheet(f"color: {tok['muted']};")
            self.t_vals[r].setText("—")
        if t is None:
            for w in (self.h_no, self.h_op, self.h_addr, self.h_src, self.h_time, self.h_st, self.d_tx, self.d_rx):
                w.setText("")
            self.h_src.setStyleSheet("")
            self.h_st.setStyleSheet("")
            self.h_reg.setText(tr("Select a transaction"))
            self.path.set([], [])
            self.path.hide()
            self.legend.hide()
            self.no_path.hide()
            self.tbar.set([])
            self.f_head.setText(tr("Fields").upper())
            return
        page, d = self.page, self.page.describe_txn(t)
        st = _status(t)
        self.h_no.setText(f"#{t['seq']}")
        self.h_op.setText(_op_text(t))
        self.h_op.setStyleSheet(f"color: {_op_color(_op_class(t), tok)};")
        self.h_reg.setText(page._reg_label(t["addr"]) if t.get("addr") is not None else
                           f"Z ×{t.get('n', 1)}" if t["op"] == "Z" else _op_text(t))
        self.h_addr.setText(_hx(t.get("addr")))
        self.h_addr.setStyleSheet(f"color: {tok['blk_ext_t']};")
        fill, ink, edge = _chip_colors(t.get("src") or "", tok)
        self.h_src.setText(t.get("src") or "")
        self.h_src.setStyleSheet(f"background: {fill}; color: {ink}; border: 1px solid {edge}; border-radius: 3px; "
                                 "padding: 1px 6px; font-size: 11px; font-weight: 600;")
        self.h_time.setText(_ts(t["time"]))
        self.h_time.setStyleSheet(f"color: {tok['muted']};")
        self.h_st.setText({"OK": "OK", "TO": "TIMEOUT", "ERR": "BUS ERROR", "WARN": "WARNING"}[st])
        self.h_st.setStyleSheet(f"background: {_st_color(st, tok)}; color: #FFFFFF; border-radius: 3px; "
                                "padding: 1px 8px; font-size: 11px; font-weight: 700;")
        # path from the client to the register
        if t.get("addr") is not None or t["op"] == "T":
            self.path.set(*self.path_of(t))
            self.path.show()
            self.legend.setText(f"<span style='color:{tok['accent']};font-weight:700'>───▶</span> {tr('request')}"
                                f"&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;<span style='color:{tok['changed']};font-weight:700'>"
                                f"◀───</span> {tr('response')}")
            self.legend.show()
            self.no_path.hide()
        else:
            self.path.hide()
            self.legend.hide()
            self.no_path.setText(tr("Link event · no bus transaction") +
                                 (f"  ·  {t.get('data')}" if t.get("data") else "") +
                                 (f"  ·  {tr('bridge idle · alive')}" if t["op"] == "Z" else ""))
            self.no_path.show()
        # raw hexbus
        raw = t.get("raw") or []
        tx = [ln[3:] for ln in raw if ln.startswith("TX ")]
        rx = [ln[3:] for ln in raw if ln.startswith("RX ")]
        show_raw = self.raw_chk.isChecked()
        if t["op"] == "Z":
            self.d_tx.setText(f"<b style='color:{tok['accent']}'>TX</b>&nbsp; —")
            self.d_rx.setText(f"<b style='color:{tok['changed']}'>RX</b>&nbsp; " + "Z" * min(t.get("n", 1), 64) +
                              (" …" if t.get("n", 1) > 64 else ""))
        elif raw:
            self.d_tx.setText(f"<b style='color:{tok['accent']}'>TX</b>&nbsp; " + (" ".join(tx) or "—"))
            self.d_rx.setText(f"<b style='color:{tok['changed']}'>RX</b>&nbsp; " + (" ".join(rx) or "—"))
        else:
            self.d_tx.setText(tr("(no hexbus lines: quiet transaction)"))
            self.d_rx.setText("")
        for w in (self.raw_head, self.d_tx, self.d_rx):
            w.setVisible(show_raw)
        # timing. queue: measured (queued by the client -> command on the port). UART: the bytes
        # counted on the port during the transaction at the line rate (8N1). The rest of the
        # round trip is the USB-serial adapter, the bridge and the AXI access.
        rtt, queue = t.get("rtt"), t.get("queue")
        try:
            baud = int(page.baud_cb.currentText())
        except ValueError:
            baud = 115200
        if t.get("tx_n") is not None:
            chars = t["tx_n"] + t.get("rx_n", 0)
        else:
            chars = sum(len(x) + 1 for x in tx + rx)
        uart = chars * 10 / baud if chars else None
        if queue is not None:
            self.t_vals[0].setText(f"{queue * 1000:.1f} ms")
        parts = [(queue, tok["blk_master_b"])] if queue else []
        if rtt is not None and uart is not None:
            uart = min(uart, rtt)
            rest = rtt - uart
            self.t_vals[1].setText(f"{uart * 1000:.1f} ms  ({chars} B)")
            self.t_vals[2].setText(f"{rest * 1000:.1f} ms")
            parts += [(uart, tok["blk_ip_b"]), (rest, tok["changed"])]
        self.tbar.set(parts)
        self.t_vals[3].setText(f"{rtt * 1000:.1f} ms" if rtt is not None else "—")
        # bit fields of the value
        self.f_head.setText((tr("Fields") + (f" · {d['reg']}" if d["reg"] else "")).upper())
        key, data = d["key"], t.get("data")
        if key and t["op"] in ("R", "W") and data is not None:
            _ip, reg = page._resolve(tuple(key))
            if reg is not None:
                from axil_studio.core import numfmt as N
                mono = theme.mono_font()
                b = theme.mono_font()
                b.setBold(True)
                for f in sorted(reg.fields, key=lambda f: -f.lsb):
                    v = f.extract(data)
                    row = QTreeWidgetItem([f.name, f.bits, N.format_value(v, f.width, f.fmt, f.meanings()),
                                           f.read_meaning(v) or _first_line(f.desc)])
                    for c in range(3):
                        row.setFont(c, mono)
                    row.setFont(0, b)
                    row.setForeground(1, QColor(tok["muted"]))
                    row.setForeground(3, QColor(tok["muted"]))
                    self.d_fields.addTopLevelItem(row)


# ==================================================================== connection panel
class _Bars(QWidget):
    """A small bar chart (RTT of the last transactions, RX bytes per second): 60 bars."""

    def __init__(self, height):
        super().__init__()
        self.values = []          # (value, colour)
        self.top = 1.0
        self.setFixedHeight(height)

    def set(self, values, top=None):
        self.values = values[-60:]
        self.top = top or max([v for v, _c in self.values] + [1])
        self.update()

    def paintEvent(self, _ev):
        p = QPainter(self)
        w = self.width() / 60.0
        x0 = self.width() - len(self.values) * w
        for i, (v, c) in enumerate(self.values):
            h = max(2.0, (self.height() - 2) * min(1.0, v / self.top))
            p.fillRect(QRectF(x0 + i * w, self.height() - h, max(1.0, w - 1), h), QColor(c))
        p.end()


class ConnectionPanel(QFrame):
    """A popup under the connection state box: the link now, with its counters."""

    def __init__(self, page):
        super().__init__(page, Qt.WindowType.Popup)
        self.page = page
        self.setObjectName("ConnPanel")
        self.setFixedWidth(420)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(1, 1, 1, 1)
        lay.setSpacing(0)
        self.head = QFrame()
        self.head.setObjectName("ConnHead")
        hl = QHBoxLayout(self.head)
        hl.setContentsMargins(12, 9, 12, 9)
        hl.setSpacing(8)
        self.dot = QLabel("●")
        hl.addWidget(self.dot)
        self.title = QLabel("")
        self.title.setObjectName("ConnTitle")
        hl.addWidget(self.title)
        hl.addStretch(1)
        self.since = _mono()
        hl.addWidget(self.since)
        lay.addWidget(self.head)
        self.msg = QLabel("")
        self.msg.setWordWrap(True)
        self.msg.setTextFormat(Qt.TextFormat.RichText)
        self.msg.setContentsMargins(12, 8, 12, 8)
        lay.addWidget(self.msg)
        self.body = QVBoxLayout()
        self.body.setSpacing(0)
        lay.addLayout(self.body)
        self.foot = QFrame()
        self.foot.setObjectName("Foot")
        self.btns = QHBoxLayout(self.foot)
        self.btns.setContentsMargins(12, 8, 12, 8)
        self.btns.setSpacing(6)
        lay.addWidget(self.foot)
        self.kv = {}              # key -> value label of the rows shown
        self.rtt_bars = self.rx_bars = None
        self._state = None
        self.timer = QTimer(self)
        self.timer.setInterval(500)
        self.timer.timeout.connect(self.refresh)

    def popup_under(self, w):
        self._state = None
        self.refresh()
        self.adjustSize()
        self.move(w.mapToGlobal(w.rect().bottomLeft()) + QPoint(0, 4))
        self.show()
        self.timer.start()

    def hideEvent(self, ev):
        self.timer.stop()
        super().hideEvent(ev)

    def _state_now(self):
        page = self.page
        if not page.link.connected:
            return "lost" if page._port_lost else "closed"
        return {"ok": "ok", "silent": "silent"}.get(page._board, "checking")

    def _build(self, state):
        """Rows and buttons of a state (refresh fills the values)."""
        tok = _tok()
        pal = {"ok": ("ok_bg", "ok_b", "ok_t", "success"), "checking": ("busy_bg", "busy_b", "busy_t", "accent"),
               "silent": ("warn_bg", "warn_b", "warn_t", "warn_dot"), "lost": ("err_bg", "err_b", "err_t", "danger"),
               "closed": ("surface2", "border", "muted", "muted")}[state]
        bg, edge, ink, dot = (tok[k] for k in pal)
        self.setStyleSheet(_style(tok) + f"""
            #ConnPanel {{ background: {tok['surface']}; border: 1px solid {tok['border']}; border-radius: 6px; }}
            #ConnHead {{ background: {bg}; border-bottom: 1px solid {edge}; border-top-left-radius: 5px;
                         border-top-right-radius: 5px; }}
            #ConnHead QLabel {{ color: {ink}; background: transparent; }}
            #ConnHead QLabel#ConnTitle {{ font-weight: 700; font-size: 14px; }}
            #KV {{ border-top: 1px solid {tok['hover']}; background: transparent; }}
            #KV QLabel#K {{ color: {tok['muted']}; }}
            #Foot {{ border-bottom-left-radius: 5px; border-bottom-right-radius: 5px; }}
        """)
        self.dot.setStyleSheet(f"color: {dot};")
        _clear(self.body)
        keys = {"ok": ["Port", "Bridge", "Board ID", "RTT min / avg / max", "@rtt", "TX / RX", "Link load", "Timeouts",
                       "Bus errors"],
                "checking": ["Port", "Bridge", "TX / RX"],
                "silent": ["Port", "Last TX", "Last RX", "Queued requests", "@rx", "@check"],
                "lost": ["Error", "Live watch", "IP interfaces", "Dropped requests", "Auto reconnect"],
                "closed": ["Port"]}[state]
        labels = {"Port": tr("Port"), "Bridge": tr("Bridge"), "RTT min / avg / max": tr("RTT min / avg / max"),
                  "TX / RX": "TX / RX", "Link load": tr("Link load"), "Timeouts": tr("Timeouts"),
                  "Bus errors": tr("Bus errors"), "Last TX": tr("Last TX"), "Last RX": tr("Last RX"),
                  "Queued requests": tr("Queued requests"), "Error": tr("Error"), "Live watch": tr("Live watch"),
                  "IP interfaces": tr("IP interfaces"), "Board ID": tr("Board ID"),
                  "Dropped requests": tr("Dropped requests"), "Auto reconnect": tr("Auto reconnect")}
        self.kv = {}
        self.rtt_bars = self.rx_bars = None
        for k in keys:
            if k == "@rtt":
                box = QWidget()
                bl = QVBoxLayout(box)
                bl.setContentsMargins(12, 2, 12, 6)
                self.rtt_bars = _Bars(34)
                bl.addWidget(self.rtt_bars)
                self.body.addWidget(box)
                continue
            if k in ("@rx", "@check"):
                box = QFrame()
                box.setObjectName("KV")
                bl = QVBoxLayout(box)
                bl.setContentsMargins(12, 6, 12, 6)
                bl.setSpacing(3)
                if k == "@rx":
                    bl.addWidget(_th(tr("RX bytes · last 60 s")))
                    self.rx_bars = _Bars(26)
                    bl.addWidget(self.rx_bars)
                else:
                    bl.addWidget(_th(tr("Check")))
                    bl.addWidget(ui.label(tr("Board powered · FPGA bitstream loaded · TX/RX not swapped · "
                                             "right port and baud"), wrap=True))
                self.body.addWidget(box)
                continue
            row = QFrame()
            row.setObjectName("KV")
            rl = QHBoxLayout(row)
            rl.setContentsMargins(12, 4, 12, 4)
            kl = QLabel(labels[k])
            kl.setObjectName("K")
            rl.addWidget(kl)
            rl.addStretch(1)
            vl = _mono()
            rl.addWidget(vl)
            self.kv[k] = vl
            self.body.addWidget(row)
        _clear(self.btns)
        page = self.page
        b = {"ok": [(tr("Probe"), None, page._ping), (tr("Reset counters"), None, page.reset_counters)],
             "checking": [(tr("Probe"), None, page._ping)],
             "silent": [(tr("Probe again"), "primary", page._ping), (tr("Change port…"), None, self._change_port)],
             "lost": [(tr("Reconnect now"), "primary", self._reconnect), (tr("Choose port…"), None, self._change_port)],
             "closed": [(tr("Connect"), "primary", self._reconnect)]}[state]
        for text, variant, slot in b:
            self.btns.addWidget(ui.button(text, None, variant, slot))
        self.btns.addStretch(1)
        if state in ("ok", "checking", "silent"):
            self.btns.addWidget(ui.button(tr("Disconnect"), None, "danger", self._disconnect))
        else:
            self.btns.addWidget(ui.button(tr("Close"), None, None, self.hide))

    def _disconnect(self):
        self.hide()
        if self.page.link.connected:
            self.page.toggle_connection()

    def _reconnect(self):
        self.hide()
        if not self.page.link.connected:
            self.page.toggle_connection()

    def _change_port(self):
        self.hide()
        if self.page.link.connected:
            self.page.toggle_connection()
        self.page.refresh_ports()
        self.page.port_cb.setFocus()
        self.page.port_cb.showPopup()

    def _set(self, key, text, color=None):
        lb = self.kv.get(key)
        if lb is not None:
            lb.setText(text)
            lb.setStyleSheet(f"color: {color};" if color else "")

    def refresh(self):
        page, link = self.page, self.page.link
        st, tok = page.cstats, _tok()
        state = self._state_now()
        if state != self._state:
            self._state = state
            self._build(state)
        now, mono_now = time.time(), time.monotonic()
        port = f"{page.port_cb.currentText()} · {page.baud_cb.currentText()} 8N1"
        tx0, rx0 = st["bytes0"]
        tx, rx = (getattr(link, "tx_bytes", 0) or 0) - tx0, (getattr(link, "rx_bytes", 0) or 0) - rx0
        seen = page._last_seen()
        last_rx = getattr(link, "last_rx", None)
        b = "font-family: '%s'; font-weight: 700;" % theme.mono_family()
        if state in ("ok", "checking"):
            self.title.setText(tr("Board responding") if state == "ok" else tr("Checking the board…"))
            up = now - st["since"] if st.get("since") else 0
            self.since.setText(tr("connected {0}").format(time.strftime("%H:%M:%S", time.gmtime(up))))
            self.msg.setText(tr("Last byte from the board {0} ago.").format(
                f"<span style=\"{b}\">{mono_now - seen:.1f} s</span>") if seen is not None else "")
            rt = list(st["rtts"])
            avg = sum(rt) / len(rt) if rt else 0
            self._set("Port", port)
            self._set("Bridge", "hexbus + hbauto" if getattr(link, "hbauto", None) else "hexbus")
            text, idst = page.board_id_text()
            self._set("Board ID", text, {"ok": tok["ok_t"], "err": tok["danger"]}.get(idst))
            self._set("RTT min / avg / max",
                      f"{min(rt) * 1000:.0f} / {avg * 1000:.0f} / {max(rt) * 1000:.0f} ms" if rt else "—")
            if self.rtt_bars is not None:
                last = rt[-60:]
                self.rtt_bars.set([(v, tok["highlight"] if v > avg * 1.5 else tok["blk_ip_b"]) for v in last],
                                  max(last) * 1.05 if last else None)
            self._set("TX / RX", f"{tx:,} B / {rx:,} B".replace(",", " "))
            self._set("Link load", f"{page._load:.0f} %")
            self._set("Timeouts", str(st["timeouts"]), tok["danger"] if st["timeouts"] else None)
            le = st["last_err"]
            self._set("Bus errors", str(st["bus_errors"]) + (f" · {le[2]} {_ts(le[0], False)}" if le else ""),
                      tok["danger"] if st["bus_errors"] else None)
        elif state == "silent":
            self.title.setText(tr("No response from board"))
            self.since.setText(tr("for {0}").format(f"{mono_now - seen:.1f} s") if seen is not None else "")
            since = _ts(now - (mono_now - last_rx)) if last_rx is not None else None
            self.msg.setText(tr("{0} is open, but nothing has come back since {1}.").format(
                page.port_cb.currentText(), f"<span style=\"{b}\">{since}</span>" if since else tr("connecting")))
            lt = st["last_tx"]
            parked = len(getattr(page.service, "_parked", []) or []) if page.service else 0
            self._set("Port", f"{page.port_cb.currentText()} " + tr("open ✓"), tok["ok_t"])
            self._set("Last TX", f"{_ts(lt['time'])} · {_op_text(lt)} {_hx(lt.get('addr'))}" if lt else "—")
            self._set("Last RX", since or tr("none yet"), tok["changed"])
            self._set("Queued requests", tr("{0} · waiting, {1} ms timeout").format(
                page.bus.pending + parked, int((getattr(link, "timeout", 0.5) or 0.5) * 1000)))
            if self.rx_bars is not None:
                hist = list(st["rx_hist"])
                deltas = [max(0, b2[1] - a[1]) for a, b2 in zip(hist, hist[1:])]
                self.rx_bars.set([(v, tok["blk_master_b"] if v else tok["err_b"]) for v in deltas])
        elif state == "lost":
            t0, err = page._port_lost
            self.title.setText(tr("Port lost"))
            self.since.setText(tr("since {0}").format(_ts(t0, False)))
            lost = page._lost or {}
            port = lost.get("port") or page.port_cb.currentText()
            self.msg.setText(tr("{0} disappeared from the system.").format(port) + (
                " " + tr("Waiting for it to come back.") if page.auto_reconnect else ""))
            self._set("Error", _first_line(err))
            n = len(page.watch)
            self._set("Live watch", (tr("paused · {0} registers") if lost.get("watch") and page.auto_reconnect
                                     else tr("stopped · {0} registers")).format(n))
            self._set("IP interfaces", ", ".join(page._clients()) or "—")
            self._set("Dropped requests", str(lost.get("dropped", 0)),
                      tok["danger"] if lost.get("dropped") else None)
            if page.auto_reconnect:
                self._set("Auto reconnect", tr("on · same port, same baud · try {0}").format(lost.get("tries", 0)),
                          tok["ok_t"])
            else:
                self._set("Auto reconnect", tr("off (Debug menu)"), tok["muted"])
        else:
            self.title.setText(tr("Not connected"))
            self.since.setText("")
            self.msg.setText(tr("Choose the port and the baud rate, then Connect."))
            self._set("Port", port)
        self.adjustSize()


# ==================================================================== link clients
CLASS_TOKENS = {"interactive": "accent", "background": "blk_ext_t", "bulk": "blk_bridge_t"}


def _box(title=None, right=None):
    box = QFrame()
    box.setObjectName("Box")
    lay = QVBoxLayout(box)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(0)
    if title is not None:
        head = QFrame()
        head.setObjectName("BoxHead")
        hl = QHBoxLayout(head)
        hl.setContentsMargins(10, 6, 10, 6)
        t = QLabel(title)
        t.setStyleSheet("font-weight: 600;")
        hl.addWidget(t)
        hl.addStretch(1)
        if right is not None:
            hl.addWidget(right)
        lay.addWidget(head)
    return box, lay


class ClientsWindow(_Window):
    """Who uses the link now, how much of it, and who holds what."""

    WINDOW_S = 5.0          # rates over the last seconds

    def __init__(self, page):
        super().__init__(page, tr("Debug Bridge – link clients"), (1360, 640))
        tok = _tok()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 18)
        lay.setSpacing(14)
        top = QHBoxLayout()
        top.setSpacing(10)
        t = QLabel(tr("Link clients"))
        t.setStyleSheet("font-weight: 700; font-size: 15px;")
        top.addWidget(t)
        self.sub = _mono(color=tok["muted"])
        top.addWidget(self.sub)
        top.addStretch(1)
        self.pause_btn = ui.button(tr("Pause all background"), None, None, self._pause_bg,
                                   tr("Stop the live watch and the FPGA periodic scan"))
        top.addWidget(self.pause_btn)
        lay.addLayout(top)

        # link load: one bar, a part per client
        box, bl = _box()
        inner = QVBoxLayout()
        inner.setContentsMargins(10, 8, 10, 8)
        inner.setSpacing(6)
        row = QHBoxLayout()
        row.addWidget(_th(tr("Link load")))
        row.addStretch(1)
        self.load_lbl = _mono()
        row.addWidget(self.load_lbl)
        inner.addLayout(row)
        self.load_bar = _Strip(16, frame=True)
        inner.addWidget(self.load_bar)
        self.legend = QLabel("")
        self.legend.setTextFormat(Qt.TextFormat.RichText)
        inner.addWidget(self.legend)
        bl.addLayout(inner)
        lay.addWidget(box)

        # clients
        box, bl = _box()
        self.tree = _dense_tree([tr("Client"), tr("Activity"), tr("Scope"), tr("Class"), tr("Rate"), tr("Queue"),
                                 tr("State")], (0,))
        self.tree.setFrameShape(QFrame.Shape.NoFrame)
        for c, w in enumerate((180, 240, 300, 110, 80, 64)):
            self.tree.setColumnWidth(c, w)
        bl.addWidget(self.tree)
        lay.addWidget(box)

        low = QHBoxLayout()
        low.setSpacing(14)
        self.scan_info = _mono(color=tok["muted"])
        box, bl = _box(tr("FPGA scan list (hbauto)"), self.scan_info)
        g = QGridLayout()
        g.setContentsMargins(10, 8, 10, 8)
        g.setSpacing(4)
        self.slot_lbls = []
        for i in range(16):
            lb = QLabel("")
            lb.setFont(theme.mono_font())
            lb.setTextFormat(Qt.TextFormat.RichText)
            self.slot_lbls.append(lb)
            g.addWidget(lb, i // 8, i % 8)
        bl.addLayout(g)
        note = ui.label(tr("Shared by all clients; any other access of the link stops it (the interface that "
                           "started it is told)."), "muted", wrap=True)
        note.setContentsMargins(10, 0, 10, 8)
        bl.addWidget(note)
        low.addWidget(box, 1, Qt.AlignmentFlag.AlignTop)

        self.force_btn = ui.button(tr("Force release"), None, "danger", self._force,
                                   tr("Take the selected lock away from its holder"))
        box, bl = _box(tr("Arbitration"), self.force_btn)
        self.locks = _dense_tree([tr("Holder"), tr("Mode"), tr("Scope")])
        self.locks.setFrameShape(QFrame.Shape.NoFrame)
        self.locks.setMaximumHeight(90)
        self.locks.itemSelectionChanged.connect(self._update_buttons)
        bl.addWidget(self.locks)
        self.rules = QVBoxLayout()
        self.rules.setSpacing(0)
        bl.addLayout(self.rules)
        low.addWidget(box, 1, Qt.AlignmentFlag.AlignTop)
        lay.addLayout(low)
        lay.addStretch(1)

        self._paused_watch = False
        self._fill_rules()
        self.timer = QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self.tick)
        self.timer.start()
        self.refresh()

    def _fill_rules(self):
        _clear(self.rules)
        tok = _tok()
        for i, (k, v) in enumerate((
                (tr("Lock scope"), tr("Address window of one block, not the whole link.")),
                (tr("Other windows"), tr("Keep running, interleaved with the lock holder.")),
                (tr("Locked window"), tr("Requests from others wait in the queue (timeout), no “busy”.")),
                (tr("Live watch"), tr("Skips locked registers, resumes on unlock.")),
                (tr("Link lock"), tr("Everything else waits; a waiting link lock goes before new window locks.")),
                (tr("Guard"), tr("No lock: writes into the window are allowed and the holder is warned.")))):
            row = QFrame()
            row.setObjectName("Rule")
            row.setStyleSheet(f"#Rule {{ background: {tok['row'] if i % 2 else tok['surface']}; "
                              f"border-top: 1px solid {tok['hover']}; }}")
            rl = QHBoxLayout(row)
            rl.setContentsMargins(10, 5, 10, 5)
            rl.setSpacing(10)
            kl = _mono(k, bold=True)
            kl.setFixedWidth(150)
            rl.addWidget(kl)
            rl.addWidget(ui.label(v, wrap=True), 1)
            self.rules.addWidget(row)

    # ---------------------------------------------------------------- data
    def _recent(self):
        now = time.time()
        out = []
        for t in reversed(self.page.txn_log):
            if now - t["time"] > self.WINDOW_S:
                break
            out.append(t)
        return out

    def rows(self):
        """[dict(name, activity, scope, cls, rate, queue, state, srcs, share)] of the link's clients."""
        page = self.page
        per, last = {}, {}
        for t in self._recent():
            src = t.get("src") or ""
            per[src] = per.get(src, 0) + max(1, t.get("n", 1))
            last.setdefault(src, t)
        rows = []
        panel_srcs = {tr("Register panel"), tr("Read all")}
        lt = next((last[s] for s in panel_srcs if s in last), None)
        rows.append({"name": tr("Register panel"), "srcs": panel_srcs,
                     "activity": (f"{_op_text(lt)} {page._reg_label(lt['addr'])}" if lt and lt.get("addr") is not None
                                  else tr("on demand: Read / Write")),
                     "scope": tr("any address"), "cls": "interactive", "queue": "0",
                     "state": tr("active") if lt else tr("idle")})
        if page.poll_timer.isActive():
            act = tr("{0} registers @ {1} ms").format(len(page.watch), page.period_sp.value())
            state = tr("paused (lock)") if page._watch_paused else tr("running")
        else:
            act, state = tr("{0} registers").format(len(page.watch)), tr("stopped")
        blocks = sorted({tuple(w["key"])[1] for w in page.watch})
        rows.append({"name": tr("Live watch"), "srcs": {tr("Live watch")}, "activity": act,
                     "scope": ", ".join(blocks) or "—", "cls": "background", "queue": "0", "state": state})
        svc = page.service
        if svc is not None:
            parked = getattr(svc, "_parked", []) or []
            for s in svc.sessions.values():
                if not (s.running or s.socket is not None):
                    continue
                src = f"{s.iface.label(language())} · {s.ip_name}"
                held = [lk for lk in page.arbiter.locks.values() if lk.owner is s]
                waiting = [p for p in parked if p["s"] is s]
                scan = svc.periodic_owner is s and getattr(page.link, "periodic_active", False)
                scope = ("LOCK " + "; ".join(f"{lk.what()} ({lk.mode})" for lk in held)) if held else s.ip_name
                bulk = any(lk.mode in (A.LINK, A.EXCLUSIVE) for lk in held)
                cls = "bulk" if bulk else ("background" if scan else "interactive")
                t = last.get(src)
                if scan:
                    act = tr("FPGA scan, {0} registers").format(len((getattr(page.link, "scan", None) or ([],))[0]))
                elif t is not None:
                    act = f"{_op_text(t)} {page._reg_label(t['addr'])}" if t.get("addr") is not None else _op_text(t)
                else:
                    act = tr("idle")
                if any(p["kind"] == "lock" for p in waiting):
                    state = tr("waiting for a lock")
                elif held:
                    state = tr("holds a lock")
                elif s.socket is None:
                    state = tr("starting")
                else:
                    state = tr("connected")
                rows.append({"name": src, "srcs": {src}, "activity": act, "scope": scope, "cls": cls,
                             "queue": str(len(waiting)), "state": state})
        known = set().union(*(r["srcs"] for r in rows))
        for src in per:
            if src and src not in known:
                rows.append({"name": src, "srcs": {src}, "activity": _op_text(last[src]), "scope": "—",
                             "cls": "interactive", "queue": "0", "state": tr("active")})
        total = sum(per.values()) or 1
        load = page._load if page.link.connected else 0.0
        for r in rows:
            n = sum(per.get(s, 0) for s in r["srcs"])
            r["rate"] = n / self.WINDOW_S
            r["share"] = load * n / total if per else 0.0
        return rows

    # ---------------------------------------------------------------- view
    def refresh(self):
        from axil_studio.tools.debug_bridge import source_chip
        page, link = self.page, self.page.link
        tok = _tok()
        try:
            baud = int(page.baud_cb.currentText())
        except ValueError:
            baud = 115200
        cap = baud / 10 / 20              # ≈ 20 characters per single read or write
        conn = f"{page.port_cb.currentText()} {baud}" if link.connected else tr("not connected")
        self.sub.setText(tr("Debug → Link clients · {0} · capacity ≈ {1} transactions/s").format(conn, f"{cap:.0f}"))
        load = page._load if link.connected else 0.0
        self.load_lbl.setText(tr("{0} % used · {1} % free").format(f"{load:.0f}", f"{100 - load:.0f}"))
        rows = self.rows()
        parts, legend = [], []
        for r in rows:
            fill, ink, edge = _chip_colors(r["name"], tok)
            c = edge if edge != fill else ink
            if r["share"] > 0:
                parts.append((r["share"], c))
            legend.append(f"<span style='color:{c}'>■</span>&nbsp;{r['name']} {r['share']:.0f} %")
        self.load_bar.set(parts, 100.0)
        self.legend.setText("&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;".join(legend))
        sel = self.tree.currentItem().text(0) if self.tree.currentItem() else None
        self.tree.clear()
        mono = theme.mono_font()
        bold = theme.mono_font()
        bold.setBold(True)
        for i, r in enumerate(rows):
            it = QTreeWidgetItem([r["name"], r["activity"], r["scope"], r["cls"].upper(), f"{r['rate']:.0f} /s",
                                  r["queue"], r["state"]])
            it.setData(0, CHIP, source_chip(r["name"], tok))
            it.setSizeHint(0, QSize(10, 30))
            for c in (2, 4, 5):
                it.setFont(c, mono)
            for c in (4, 5):
                it.setTextAlignment(c, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            f = QFont(it.font(3))
            f.setBold(True)
            it.setFont(3, f)
            it.setForeground(3, QColor(tok[CLASS_TOKENS[r["cls"]]]))
            if r["scope"].startswith("LOCK"):
                it.setFont(2, bold)
                it.setForeground(2, QColor(tok["blk_bridge_t"]))
            else:
                it.setForeground(2, QColor(tok["blk_ext_t"]))
            it.setToolTip(2, r["scope"])
            self.tree.addTopLevelItem(it)
            if r["name"] == sel:
                self.tree.setCurrentItem(it)
        self.tree.setFixedHeight(self.tree.header().sizeHint().height() + 30 * max(3, len(rows)) + 6)
        # FPGA scan list
        scan = getattr(link, "scan", None) if getattr(link, "periodic_active", False) else None
        addrs = scan[0] if scan else []
        owner = page.service.periodic_owner if page.service is not None else None
        if scan:
            self.scan_info.setText(tr("{0} / 16 slots · every {1} clk").format(
                len(addrs), f"{scan[1]:,}".replace(",", " ")) + (f" · {owner.ip_name}" if owner else ""))
        else:
            self.scan_info.setText(tr("not running"))
        for i, lb in enumerate(self.slot_lbls):
            if i < len(addrs):
                name = page._reg_label(addrs[i])
                fill, ink, border = tok["blk_master"], tok["blk_master_t"], f"1px solid {tok['blk_master_b']}"
                lb.setToolTip(hex32(addrs[i]))
            else:
                name = tr("free")
                fill, ink, border = tok["row"], tok["bit_off"], f"1px dashed {tok['border']}"
                lb.setToolTip("")
            lb.setText(f"<span style='font-size:10px'>{i}</span><br><b>{name}</b>")
            lb.setStyleSheet(f"background: {fill}; color: {ink}; border: {border}; border-radius: 3px; "
                             "padding: 3px 6px;")
        # locks
        cur = {it.data(0, ROLE) for it in self.locks.selectedItems()}
        self.locks.clear()
        for lk in page.arbiter.locks.values():
            it = QTreeWidgetItem([lk.label, lk.mode, lk.what()])
            it.setData(0, ROLE, lk.id)
            it.setFont(2, mono)
            it.setForeground(2, QColor(tok["blk_bridge_t"]))
            self.locks.addTopLevelItem(it)
            it.setSelected(lk.id in cur)
        if not page.arbiter.locks:
            it = QTreeWidgetItem([tr("no locks"), "", ""])
            it.setForeground(0, QColor(tok["muted"]))
            it.setFlags(Qt.ItemFlag.NoItemFlags)
            self.locks.addTopLevelItem(it)
        self._update_buttons()

    def _retheme(self, *_):
        super()._retheme()
        self._fill_rules()
        self.refresh()

    def _update_buttons(self):
        self.force_btn.setEnabled(any(it.data(0, ROLE) is not None for it in self.locks.selectedItems()))
        self.pause_btn.setText(tr("Resume live watch") if self._paused_watch else tr("Pause all background"))

    def _force(self):
        ids = [it.data(0, ROLE) for it in self.locks.selectedItems() if it.data(0, ROLE) is not None]
        if ids:
            self.page.force_release(ids)
            self.refresh()

    def _pause_bg(self):
        page = self.page
        if self._paused_watch:
            self._paused_watch = False
            if not page.poll_timer.isActive() and page.watch:
                page.toggle_poll()
        else:
            if page.poll_timer.isActive():
                page.toggle_poll()
                self._paused_watch = True
            if page.service is not None:
                page.service._stop_periodic()
        self.refresh()

    def tick(self):
        if self.isVisible():
            self.refresh()
