"""Detail views of the Debug Bridge, opened from its main page:

* TrafficWindow: every transaction with filters, pause, CSV export and the detail of one
  transaction (request, response, bit fields, raw hexbus lines, timing). "Expand" on the traffic
  card.
* ConnectionPanel: what the link is doing now (board answering / silent / port lost) with the
  counters behind it. A click on the connection state box.
* ClientsWindow: who uses the link: the screens of the page and the IP interfaces, their share
  of the link, the FPGA scan list and the locks. "Clients" on the status strip.

They read the page's state (`page.txn_log`, `page.cstats`, `page.service`, `page.arbiter` …) and
refresh themselves; they keep no state of their own that the page needs.
"""

import csv
import time

from PySide6.QtCore import QPoint, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFileDialog, QFrame, QGridLayout, QHBoxLayout, QHeaderView,
                               QLabel, QPlainTextEdit, QProgressBar, QPushButton, QSplitter, QTreeWidget,
                               QTreeWidgetItem, QVBoxLayout, QWidget)

from axil_studio import theme, ui
from axil_studio.core import arbiter as A
from axil_studio.core.model import hex32
from axil_studio.i18n import language, tr

ROLE = Qt.ItemDataRole.UserRole
MAX_ROWS = 5000


def _ts(t, ms=True):
    s = time.strftime("%H:%M:%S", time.localtime(t))
    return s + f".{int(t * 1000) % 1000:03d}" if ms else s


def _op_class(t):
    return {"W": "W", "WB": "W", "R": "R", "RB": "Rn", "P": "SCAN"}.get(t["op"], "LINK")


def _status(t):
    err = t.get("err")
    if not err and t["op"] != "ERR":
        return "OK"
    return "TO" if err and ("imeout" in err or "zaman" in err.lower()) else "ERR"


def _kv_grid():
    g = QGridLayout()
    g.setContentsMargins(0, 0, 0, 0)
    g.setHorizontalSpacing(14)
    g.setVerticalSpacing(3)
    g.setColumnStretch(1, 1)
    return g


def _fill_kv(grid, rows):
    """Replace the rows of a key / value grid."""
    while grid.count():
        w = grid.takeAt(0).widget()
        if w is not None:
            w.deleteLater()
    mono = theme.mono_font()
    for r, (k, v) in enumerate(rows):
        kl = ui.label(k, "muted")
        vl = QLabel(v)
        vl.setFont(mono)
        vl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        vl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        grid.addWidget(kl, r, 0)
        grid.addWidget(vl, r, 1)


class _Window(QWidget):
    """A top-level window of the page (closes with it)."""

    def __init__(self, page, title, size):
        super().__init__(page, Qt.WindowType.Window)
        self.page = page
        self.setObjectName("Page")
        self.setWindowTitle(title)
        self.resize(*size)
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(14, 12, 14, 12)
        self.lay.setSpacing(10)


# ==================================================================== traffic
class TrafficWindow(_Window):
    OPS = ("W", "R", "Rn", "SCAN", "LINK")
    STS = ("OK", "TO", "ERR")

    def __init__(self, page):
        super().__init__(page, tr("Debug Bridge – traffic"), (1380, 800))
        from axil_studio.tools.debug_bridge import _ChipDelegate         # (imported here: no cycle)
        top = QHBoxLayout()
        top.setSpacing(8)
        top.addWidget(ui.label(tr("Traffic"), "cardTitle"))
        self.info = ui.label("", "muted")
        top.addWidget(self.info)
        top.addStretch(1)
        self.pause_btn = ui.button(tr("Pause"), None, "ghost", None)
        self.pause_btn.setCheckable(True)
        self.pause_btn.toggled.connect(self._pause)
        top.addWidget(self.pause_btn)
        top.addWidget(ui.button(tr("Clear"), None, "ghost", self.clear))
        top.addWidget(ui.button(tr("Export CSV…"), None, "ghost", self.export_csv))
        self.lay.addLayout(top)

        opts = QHBoxLayout()
        opts.setSpacing(14)
        self.bg_chk = QCheckBox(tr("Background reads"))
        self.bg_chk.setChecked(page.bg_chk.isChecked())
        self.bg_chk.toggled.connect(self.refill)
        self.raw_chk = QCheckBox(tr("Raw hexbus"))
        self.raw_chk.setChecked(True)
        self.raw_chk.toggled.connect(lambda *_: self._show(self.tree.currentItem()))
        self.auto_chk = QCheckBox(tr("Auto-scroll"))
        self.auto_chk.setChecked(True)
        for w in (self.bg_chk, self.raw_chk, self.auto_chk):
            opts.addWidget(w)
        opts.addSpacing(16)
        opts.addWidget(ui.label(tr("Source"), "muted"))
        self.src_cb = QComboBox()
        self.src_cb.setMinimumWidth(200)
        self.src_cb.addItem(tr("All"), "")
        self.src_cb.currentIndexChanged.connect(self.refill)
        opts.addWidget(self.src_cb)
        opts.addWidget(ui.label(tr("Target block"), "muted"))
        self.tgt_cb = QComboBox()
        self.tgt_cb.setMinimumWidth(220)
        self.tgt_cb.currentIndexChanged.connect(self.refill)
        opts.addWidget(self.tgt_cb)
        opts.addWidget(ui.label(tr("Op / status"), "muted"))
        self.toggles = {}
        for key in self.OPS + self.STS:
            b = QPushButton(key)
            b.setCheckable(True)
            b.setChecked(True)
            b.setProperty("variant", "ghost")
            b.setMinimumWidth(max(44, b.fontMetrics().horizontalAdvance(key) + 30))
            b.toggled.connect(self.refill)
            self.toggles[key] = b
            opts.addWidget(b)
            if key == self.OPS[-1]:
                opts.addSpacing(6)
        opts.addStretch(1)
        self.lay.addLayout(opts)

        split = QSplitter(Qt.Orientation.Horizontal)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["#", tr("Time"), "Δt ms", tr("Source"), tr("Op"), tr("Target block"), tr("Address"),
                                   tr("Register"), tr("Data"), tr("Decoded"), "RTT", "St"])
        self.tree.setRootIsDecorated(False)
        self.tree.setUniformRowHeights(True)
        self.tree.setItemDelegateForColumn(3, _ChipDelegate(self.tree))
        hdr = self.tree.header()
        hdr.setStretchLastSection(False)
        for c, w in enumerate((56, 98, 60, 160, 70, 190, 92, 130, 150, 260, 58, 36)):
            self.tree.setColumnWidth(c, w)
        hdr.setSectionResizeMode(9, QHeaderView.ResizeMode.Stretch)
        self.tree.currentItemChanged.connect(lambda it, _p: self._show(it))
        self.tree.itemDoubleClicked.connect(self._goto)
        split.addWidget(self.tree)

        det = QWidget()
        dl = QVBoxLayout(det)
        dl.setContentsMargins(10, 0, 0, 0)
        dl.setSpacing(6)
        self.d_title = ui.label(tr("Select a transaction"), "cardTitle")
        dl.addWidget(self.d_title)
        self.d_where = ui.label("", "muted")
        dl.addWidget(self.d_where)
        self.d_req = QLabel("")
        self.d_res = QLabel("")
        for w in (self.d_req, self.d_res):
            w.setFont(theme.mono_font())
            w.setWordWrap(True)
            w.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            dl.addWidget(w)
        dl.addWidget(ui.label(tr("Bit fields"), "section"))
        self.d_fields = QTreeWidget()
        self.d_fields.setHeaderLabels([tr("Bit field"), tr("Bits"), tr("Value"), tr("Meaning")])
        self.d_fields.setRootIsDecorated(False)
        self.d_fields.header().setStretchLastSection(True)
        dl.addWidget(self.d_fields, 2)
        self.d_raw_lbl = ui.label(tr("Raw hexbus"), "section")
        dl.addWidget(self.d_raw_lbl)
        self.d_raw = QPlainTextEdit()
        self.d_raw.setReadOnly(True)
        self.d_raw.setProperty("mono", "true")
        self.d_raw.setMaximumHeight(120)
        dl.addWidget(self.d_raw)
        dl.addWidget(ui.label(tr("Timing"), "section"))
        self.d_timing = _kv_grid()
        dl.addLayout(self.d_timing)
        split.addWidget(det)
        split.setStretchFactor(0, 1)
        split.setSizes([1000, 380])
        self.lay.addWidget(split, 1)

        self._buf = []
        self._held = 0
        self._sources = set()
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(100)
        self._timer.timeout.connect(self._flush)
        self._fill_targets()
        self.refill()

    # ---------------------------------------------------------------- filters
    def _fill_targets(self):
        cur = self.tgt_cb.currentData()
        self.tgt_cb.blockSignals(True)
        self.tgt_cb.clear()
        self.tgt_cb.addItem(tr("All"), "")
        paths = sorted({" / ".join(p) for _lo, _hi, _g, _ip, p in self.page._addr_index})
        for p in paths:
            self.tgt_cb.addItem(p, p)
        i = self.tgt_cb.findData(cur)
        self.tgt_cb.setCurrentIndex(max(0, i))
        self.tgt_cb.blockSignals(False)

    def _add_source(self, src):
        if src and src not in self._sources:
            self._sources.add(src)
            self.src_cb.addItem(src, src)

    def match(self, t):
        if t.get("quiet") and not self.bg_chk.isChecked():
            return False
        src = self.src_cb.currentData()
        if src and t.get("src") != src:
            return False
        tgt = self.tgt_cb.currentData()
        if tgt:
            d = self.page.describe_txn(t)
            if not (d["target"] == tgt or d["target"].startswith(tgt + " / ")):
                return False
        return self.toggles[_op_class(t)].isChecked() and self.toggles[_status(t)].isChecked()

    # ---------------------------------------------------------------- rows
    def _item(self, t):
        from axil_studio.tools.debug_bridge import CHIP, source_chip
        tok = theme.manager().tokens
        d = self.page.describe_txn(t)
        dt = t.get("dt")
        it = QTreeWidgetItem([str(t["seq"]), _ts(t["time"]), "" if dt is None else f"{dt * 1000:.1f}",
                              t.get("src") or "", d["op"], d["target"], d["addr"], d["reg"], d["data"],
                              d["decoded"], d["rtt"], d["st"]])
        mono = theme.mono_font()
        for c in (0, 1, 2, 5, 6, 7, 8, 9, 10):
            it.setFont(c, mono)
        for c in (0, 1, 2, 6, 10):
            it.setForeground(c, QColor(tok["muted"]))
        if t.get("src"):
            it.setData(3, CHIP, source_chip(t["src"], tok))
        bold = theme.mono_font()
        bold.setBold(True)
        it.setFont(4, bold)
        it.setFont(11, bold)
        cls = _op_class(t)
        it.setForeground(4, QColor(tok["accent"] if cls == "W" else tok["op_read"] if cls in ("R", "Rn", "SCAN")
                                   else tok["muted"]))
        st = _status(t)
        it.setForeground(11, QColor(tok["success"] if st == "OK" else tok["danger"]))
        if st != "OK":
            it.setToolTip(11, t.get("err") or "")
            for c in (8, 9):
                it.setForeground(c, QColor(tok["danger"]))
        it.setToolTip(9, d["decoded"])
        it.setData(0, ROLE, t)
        return it

    def refill(self, *_):
        self.tree.clear()
        log = self.page.txn_log
        for t in log:
            self._add_source(t.get("src"))
        rows = [t for t in log if self.match(t)][-MAX_ROWS:]
        self.tree.addTopLevelItems([self._item(t) for t in rows])
        if self.auto_chk.isChecked():
            self.tree.scrollToBottom()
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
        for t in buf:
            self._add_source(t.get("src"))
        items = [self._item(t) for t in buf if self.match(t)]
        if items:
            self.tree.addTopLevelItems(items)
            for _ in range(max(0, self.tree.topLevelItemCount() - MAX_ROWS)):
                self.tree.takeTopLevelItem(0)
            if self.auto_chk.isChecked():
                self.tree.scrollToBottom()
        self._update_info()

    def _update_info(self):
        parts = [tr("{0} shown").format(self.tree.topLevelItemCount()),
                 tr("{0} transactions").format(len(self.page.txn_log))]
        if self.pause_btn.isChecked():
            parts.append(tr("paused · {0} new").format(self._held))
        self.info.setText("  ·  ".join(parts))

    def _pause(self, on):
        self.pause_btn.setText(tr("Resume") if on else tr("Pause"))
        if not on:
            self._held = 0
            self.refill()
        self._update_info()

    def clear(self):
        self.page.clear_traffic()
        self.refill()

    def export_csv(self):
        path, _ = QFileDialog.getSaveFileName(self, tr("Export CSV…"), "traffic.csv", "CSV (*.csv)")
        if not path:
            return
        with open(path, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["seq", "time", "dt_ms", "source", "op", "target", "address", "register", "data",
                        "decoded", "rtt_ms", "status", "error"])
            for t in self.page.txn_log:
                if not self.match(t):
                    continue
                d = self.page.describe_txn(t)
                w.writerow([t["seq"], _ts(t["time"]), "" if t.get("dt") is None else f"{t['dt'] * 1000:.3f}",
                            t.get("src") or "", t["op"], d["target"], d["addr"], d["reg"], d["data"], d["decoded"],
                            "" if t.get("rtt") is None else f"{t['rtt'] * 1000:.1f}", _status(t), t.get("err") or ""])

    # ---------------------------------------------------------------- detail
    def _goto(self, it, _col=0):
        t = it.data(0, ROLE) if it else None
        d = self.page.describe_txn(t) if t else None
        if d and d["key"]:
            self.page.select_key(tuple(d["key"]))
            self.page.rtabs.show_page(self.page.reg_card)
            self.page.window().raise_()
            self.page.window().activateWindow()

    def _show(self, it):
        t = it.data(0, ROLE) if it else None
        self.d_fields.clear()
        if t is None:
            self.d_title.setText(tr("Select a transaction"))
            for w in (self.d_where, self.d_req, self.d_res):
                w.setText("")
            self.d_raw.clear()
            _fill_kv(self.d_timing, [])
            return
        page, d, op = self.page, self.page.describe_txn(t), t["op"]
        data, n, addr = t.get("data"), t.get("n", 1), t.get("addr")
        name = page._reg_label(addr) if addr is not None else ""
        self.d_title.setText(f"{d['op']}  {name}".strip())
        self.d_where.setText(f"{t.get('src') or ''}  →  {d['target'] or '—'}")
        err = t.get("err")
        a = hex32(addr) if addr is not None else ""
        if op == "W":
            req, res = f"───▶ W {a}  {hex32(data) if data is not None else ''}", "◀─── ack"
        elif op == "R":
            req, res = f"───▶ R {a}", f"◀─── {hex32(data) if data is not None else ''}"
        elif op == "RB":
            req = f"───▶ R ×{n} {a}…"
            res = "◀─── " + " ".join(hex32(v) for v in (data or [])[:16]) + (" …" if data and len(data) > 16 else "")
        elif op == "WB":
            req = f"───▶ W ×{n} {a}…  " + " ".join(hex32(v) for v in (data or [])[:16])
            res = "◀─── ack"
        elif op == "P":
            req = f"───▶ SCAN ×{n}  " + ", ".join(hex32(v) for v in (data or []))
            res = "◀─── " + tr("periodic samples follow (hbauto)")
        elif op == "T":
            req, res = "───▶ T  " + tr("(bridge reset, no bus access)"), "◀─── T"
        else:
            req, res = tr("Link event · no bus transaction"), str(data or "")
        if err:
            res = f"◀─── {_status(t)}  {err}"
        elif t.get("rtt") is not None:
            res += f"   ({t['rtt'] * 1000:.1f} ms)"
        self.d_req.setText(req)
        self.d_res.setText(res)
        tok = theme.manager().tokens
        self.d_res.setStyleSheet(f"color: {tok['danger']};" if err else "")
        # bit fields of the register (one value: R / W)
        key = d["key"]
        if key and op in ("R", "W") and data is not None:
            ip, reg = page._resolve(tuple(key))
            if reg is not None:
                from axil_studio.core import numfmt as N
                mono = theme.mono_font()
                for f in sorted(reg.fields, key=lambda f: -f.lsb):
                    v = f.extract(data)
                    row = QTreeWidgetItem([f.name, f.bits, N.format_value(v, f.width, f.fmt, f.meanings()),
                                           f.read_meaning(v) or ""])
                    row.setFont(1, mono)
                    row.setFont(2, mono)
                    self.d_fields.addTopLevelItem(row)
                self.d_fields.resizeColumnToContents(0)
        raw = self.raw_chk.isChecked()
        self.d_raw_lbl.setVisible(raw)
        self.d_raw.setVisible(raw)
        self.d_raw.setPlainText("\n".join(t.get("raw") or []) or tr("(no hexbus lines: quiet transaction)"))
        rows = [(tr("Time"), _ts(t["time"])),
                (tr("Since the previous"), "—" if t.get("dt") is None else f"{t['dt'] * 1000:.1f} ms"),
                ("RTT", d["rtt"] or "—"), (tr("Words"), str(n)),
                (tr("Background"), tr("yes") if t.get("quiet") else tr("no"))]
        _fill_kv(self.d_timing, rows)



# ==================================================================== connection panel
class _Spark(QWidget):
    """RX bytes per second over the last minute."""

    def __init__(self, page):
        super().__init__()
        self.page = page
        self.setMinimumHeight(38)
        self.setMaximumHeight(38)

    def paintEvent(self, _ev):
        hist = list(self.page.cstats["rx_hist"])
        tok = theme.manager().tokens
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(tok["surface2"]))
        deltas = [max(0, b[1] - a[1]) for a, b in zip(hist, hist[1:])]
        if deltas:
            top = max(max(deltas), 1)
            w = self.width() / 60.0
            x0 = self.width() - len(deltas) * w
            for i, v in enumerate(deltas):
                h = (self.height() - 4) * v / top
                p.fillRect(QRectF(x0 + i * w + 0.5, self.height() - 2 - h, max(1.0, w - 1), max(h, 1 if v else 0)),
                           QColor(tok["accent"] if v else tok["border"]))
        p.end()


class ConnectionPanel(QFrame):
    """A popup under the connection state box: the link now, with its counters."""

    def __init__(self, page):
        super().__init__(page, Qt.WindowType.Popup)
        self.page = page
        self.setObjectName("Card")
        self.setMinimumWidth(400)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(8)
        head = QHBoxLayout()
        self.title = ui.label("", "cardTitle")
        head.addWidget(self.title)
        head.addStretch(1)
        self.since = ui.label("", "muted")
        head.addWidget(self.since)
        lay.addLayout(head)
        self.msg = ui.label("", "muted", wrap=True)
        lay.addWidget(self.msg)
        self.kv = _kv_grid()
        lay.addLayout(self.kv)
        self.spark_lbl = ui.label(tr("RX bytes · last 60 s"), "section")
        lay.addWidget(self.spark_lbl)
        self.spark = _Spark(page)
        lay.addWidget(self.spark)
        self.check = ui.label("", "muted", wrap=True)
        lay.addWidget(self.check)
        self.btns = QHBoxLayout()
        self.btns.setSpacing(6)
        lay.addLayout(self.btns)
        self._state = None
        self.timer = QTimer(self)
        self.timer.setInterval(500)
        self.timer.timeout.connect(self.refresh)

    def popup_under(self, w):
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

    def _buttons(self, state):
        while self.btns.count():
            w = self.btns.takeAt(0).widget()
            if w is not None:
                w.deleteLater()
        page = self.page
        b = []
        if state in ("ok", "checking"):
            b = [(tr("Probe"), None, page._ping), (tr("Reset counters"), None, page.reset_counters)]
        elif state == "silent":
            b = [(tr("Probe again"), None, page._ping), (tr("Change port…"), None, self._change_port)]
        elif state == "lost":
            b = [(tr("Reconnect"), "primary", self._reconnect), (tr("Change port…"), None, self._change_port)]
        else:
            b = [(tr("Connect"), "primary", self._reconnect)]
        for text, variant, slot in b:
            self.btns.addWidget(ui.button(text, None, variant or "ghost", slot))
        self.btns.addStretch(1)
        if state in ("ok", "checking", "silent"):
            self.btns.addWidget(ui.button(tr("Disconnect"), None, "danger", self._disconnect))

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

    def refresh(self):
        page, link = self.page, self.page.link
        st, tok = page.cstats, theme.manager().tokens
        state = self._state_now()
        if state != self._state:
            self._state = state
            self._buttons(state)
        now, mono_now = time.time(), time.monotonic()
        port = f"{page.port_cb.currentText()} · {page.baud_cb.currentText()} 8N1"
        tx0, rx0 = st["bytes0"]
        tx, rx = (getattr(link, "tx_bytes", 0) or 0) - tx0, (getattr(link, "rx_bytes", 0) or 0) - rx0
        seen = page._last_seen()
        last_rx = getattr(link, "last_rx", None)
        color = {"ok": "ok_t", "silent": "err_t", "lost": "err_t", "checking": "busy_t"}.get(state, "muted")
        self.title.setStyleSheet(f"color: {tok[color]};")
        check = ""
        if state in ("ok", "checking"):
            self.title.setText("● " + (tr("Board responding") if state == "ok" else tr("Checking the board…")))
            up = now - st["since"] if st.get("since") else 0
            self.since.setText(tr("connected {0}").format(time.strftime("%H:%M:%S", time.gmtime(up))))
            self.msg.setText(tr("Last answer from the board {0} ago.").format(
                f"{mono_now - seen:.1f} s") if seen is not None else "")
            rt = list(st["rtts"])
            rtt = (f"{min(rt) * 1000:.0f} / {sum(rt) / len(rt) * 1000:.0f} / {max(rt) * 1000:.0f} ms" if rt else "—")
            le = st["last_err"]
            rows = [(tr("Port"), port),
                    (tr("Bridge"), "hexbus + hbauto" if getattr(link, "hbauto", None) else "hexbus"),
                    (tr("RTT min / avg / max"), rtt),
                    ("TX / RX", f"{tx:,} B / {rx:,} B".replace(",", " ")),
                    (tr("Link load"), f"{page._load:.0f} %"),
                    (tr("Timeouts"), str(st["timeouts"])),
                    (tr("Bus errors"), str(st["bus_errors"]) + (f" · {le[2]} {_ts(le[0], False)}" if le else ""))]
        elif state == "silent":
            self.title.setText("● " + tr("No response from the board"))
            self.since.setText(tr("for {0}").format(f"{mono_now - seen:.1f} s") if seen is not None else "")
            self.msg.setText(tr("{0} is open, but nothing has come back from the bridge.").format(page.port_cb.currentText()))
            lt = st["last_tx"]
            parked = len(getattr(page.service, "_parked", []) or []) if page.service else 0
            rows = [(tr("Port"), port + "  " + tr("open ✓")),
                    (tr("Last TX"), f"{_ts(lt['time'])} · {lt['op']} {hex32(lt['addr']) if lt.get('addr') is not None else ''}"
                     if lt else "—"),
                    (tr("Last RX"), _ts(now - (mono_now - last_rx)) if last_rx is not None else tr("none yet")),
                    (tr("Queued requests"), str(page.bus.pending + parked)),
                    (tr("Timeouts"), str(st["timeouts"]))]
            check = tr("Check: board powered · FPGA bitstream loaded · TX/RX not swapped · right port and baud")
        elif state == "lost":
            t0, err = page._port_lost
            self.title.setText("● " + tr("Port lost"))
            self.since.setText(tr("since {0}").format(_ts(t0, False)))
            self.msg.setText(tr("{0} disappeared from the system.").format(page.port_cb.currentText()))
            clients = page._clients()
            rows = [(tr("Error"), err),
                    (tr("Live watch"), tr("stopped · {0} registers").format(len(page.watch))),
                    (tr("IP interfaces"), ", ".join(clients) or "—"),
                    ("TX / RX", f"{tx:,} B / {rx:,} B".replace(",", " "))]
            check = tr("Plug the board back in, then Reconnect (same port and baud) or choose another port.")
        else:
            self.title.setText("● " + tr("Not connected"))
            self.since.setText("")
            self.msg.setText(tr("Choose the port and the baud rate, then Connect."))
            rows = [(tr("Port"), port)]
        _fill_kv(self.kv, rows)
        spark = state in ("ok", "checking", "silent")
        self.spark_lbl.setVisible(spark)
        self.spark.setVisible(spark)
        self.spark.update()
        self.check.setText(check)
        self.check.setVisible(bool(check))
        self.adjustSize()


# ==================================================================== link clients
CLASS_TOKENS = {"interactive": "accent", "background": "muted", "bulk": "blk_bridge_t"}


class ClientsWindow(_Window):
    """Who uses the link now, how much of it, and who holds what."""

    WINDOW_S = 5.0          # rates over the last seconds

    def __init__(self, page):
        super().__init__(page, tr("Debug Bridge – link clients"), (1100, 760))
        from axil_studio.tools.debug_bridge import _ChipDelegate
        top = QHBoxLayout()
        top.setSpacing(8)
        col = QVBoxLayout()
        col.setSpacing(0)
        col.addWidget(ui.label(tr("Link clients"), "cardTitle"))
        self.sub = ui.label("", "muted")
        col.addWidget(self.sub)
        top.addLayout(col, 1)
        self.pause_btn = ui.button(tr("Pause all background"), None, "ghost", self._pause_bg,
                                   tr("Stop the live watch and the FPGA periodic scan"))
        top.addWidget(self.pause_btn, 0, Qt.AlignmentFlag.AlignTop)
        self.lay.addLayout(top)

        # link load: total and per client
        self.load_card = ui.Card(margins=10, spacing=6)
        self.load_lbl = QLabel("")
        self.load_lbl.setFont(theme.mono_font())
        self.load_card.lay.addWidget(self.load_lbl)
        self.load_bar = QProgressBar()
        self.load_bar.setRange(0, 100)
        self.load_bar.setTextVisible(False)
        self.load_bar.setMaximumHeight(8)
        self.load_card.lay.addWidget(self.load_bar)
        self.share = QGridLayout()
        self.share.setHorizontalSpacing(12)
        self.share.setVerticalSpacing(3)
        self.load_card.lay.addLayout(self.share)
        self.lay.addWidget(self.load_card)

        self.tree = QTreeWidget()
        self.tree.setHeaderLabels([tr("Client"), tr("Activity"), tr("Scope"), tr("Class"), tr("Rate"), tr("Queue"),
                                   tr("State")])
        self.tree.setRootIsDecorated(False)
        self.tree.setItemDelegateForColumn(0, _ChipDelegate(self.tree))
        for c, w in enumerate((200, 230, 260, 118, 70, 56)):
            self.tree.setColumnWidth(c, w)
        self.lay.addWidget(self.tree, 1)

        low = QHBoxLayout()
        low.setSpacing(10)
        scan = ui.Card(tr("FPGA scan list (hbauto)"), margins=10, spacing=6)
        self.scan_info = scan.add_action(ui.label("", "muted"))
        self.slots = QGridLayout()
        self.slots.setSpacing(4)
        self.slot_lbls = []
        for i in range(16):
            lb = QLabel("")
            lb.setFont(theme.mono_font())
            lb.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lb.setMinimumHeight(34)
            self.slot_lbls.append(lb)
            self.slots.addWidget(lb, i // 4, i % 4)
        scan.lay.addLayout(self.slots)
        scan.lay.addWidget(ui.label(tr("Shared by all clients; any other access of the link stops it "
                                       "(the interface that started it is told)."), "muted", wrap=True))
        low.addWidget(scan, 1)
        arb = ui.Card(tr("Arbitration"), margins=10, spacing=6)
        self.force_btn = arb.add_action(ui.button(tr("Force release"), None, "danger", self._force,
                                                  tr("Take the selected lock away from its holder")))
        self.locks = QTreeWidget()
        self.locks.setHeaderLabels([tr("Holder"), tr("Mode"), tr("Scope")])
        self.locks.setRootIsDecorated(False)
        self.locks.setMaximumHeight(110)
        self.locks.itemSelectionChanged.connect(self._update_buttons)
        arb.lay.addWidget(self.locks)
        rules = QGridLayout()
        rules.setHorizontalSpacing(10)
        rules.setVerticalSpacing(2)
        for r, (k, v) in enumerate((
                (tr("Window lock"), tr("Address window of one block, not the whole link.")),
                (tr("Other windows"), tr("Keep running, interleaved with the lock holder.")),
                (tr("Locked window"), tr("Requests from others wait in the queue (timeout), no “busy”.")),
                (tr("Link lock"), tr("Everything else waits; a waiting link lock goes before new window locks.")),
                (tr("Guard"), tr("No lock: writes into the window are allowed and the holder is warned.")))):
            kl = QLabel(k)
            kl.setStyleSheet("font-weight: 600;")
            rules.addWidget(kl, r, 0, Qt.AlignmentFlag.AlignTop)
            rules.addWidget(ui.label(v, "muted", wrap=True), r, 1)
        rules.setColumnStretch(1, 1)
        arb.lay.addLayout(rules)
        low.addWidget(arb, 1)
        self.lay.addLayout(low)
        self._paused_watch = False
        self._share = {}                  # client name -> (label, bar, percent) of the load share
        self.timer = QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self.tick)
        self.timer.start()
        self.refresh()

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
        """[dict(name, activity, scope, cls, rate, queue, state, srcs)] of the link's clients."""
        page = self.page
        recent = self._recent()
        per = {}
        last = {}
        for t in recent:
            src = t.get("src") or ""
            per[src] = per.get(src, 0) + max(1, t.get("n", 1))
            last.setdefault(src, t)
        rows = []
        panel_srcs = {tr("Register panel"), tr("Read all")}
        lt = next((last[s] for s in panel_srcs if s in last), None)
        rows.append({"name": tr("Register panel"), "srcs": panel_srcs,
                     "activity": (f"{lt['op']} {page._reg_label(lt['addr'])}" if lt and lt.get("addr") is not None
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
                if held:
                    scope = "LOCK " + "; ".join(f"{lk.what()} ({lk.mode})" for lk in held)
                else:
                    scope = s.ip_name
                bulk = any(lk.mode in (A.LINK, A.EXCLUSIVE) for lk in held)
                cls = "bulk" if bulk else ("background" if scan else "interactive")
                t = last.get(src)
                if scan:
                    act = tr("FPGA scan, {0} registers").format(len((getattr(page.link, "scan", None) or ([],))[0]))
                elif t is not None:
                    act = f"{t['op']} {page._reg_label(t['addr'])}" if t.get("addr") is not None else t["op"]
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
        for src, n in per.items():
            if src and src not in known:
                t = last[src]
                rows.append({"name": src, "srcs": {src}, "activity": t["op"], "scope": "—", "cls": "interactive",
                             "queue": "0", "state": tr("active")})
        total = sum(per.values()) or 1
        for r in rows:
            n = sum(per.get(s, 0) for s in r["srcs"])
            r["rate"] = n / self.WINDOW_S
            r["share"] = page._load * n / total if per else 0.0
        return rows

    # ---------------------------------------------------------------- view
    def refresh(self):
        from axil_studio.tools.debug_bridge import CHIP, source_chip
        page, link = self.page, self.page.link
        tok = theme.manager().tokens
        try:
            baud = int(page.baud_cb.currentText())
        except ValueError:
            baud = 115200
        cap = baud / 10 / 20              # ≈ 20 characters per single read or write
        conn = (f"{page.port_cb.currentText()} {baud}" if link.connected else tr("not connected"))
        self.sub.setText(tr("{0} · capacity ≈ {1} transactions/s").format(conn, f"{cap:.0f}"))
        load = page._load if link.connected else 0.0
        self.load_lbl.setText(tr("Link load {0} % used · {1} % free").format(f"{load:.0f}", f"{100 - load:.0f}"))
        self.load_bar.setValue(round(load))
        rows = self.rows()
        for r in rows:
            if r["name"] not in self._share:
                name = QLabel(r["name"])
                bar = QProgressBar()
                bar.setRange(0, 1000)
                bar.setTextVisible(False)
                bar.setMaximumHeight(6)
                pct = QLabel("")
                pct.setFont(theme.mono_font())
                pct.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                pct.setMinimumWidth(44)
                i = len(self._share)
                self.share.addWidget(name, i // 2, (i % 2) * 3)
                self.share.addWidget(bar, i // 2, (i % 2) * 3 + 1)
                self.share.addWidget(pct, i // 2, (i % 2) * 3 + 2)
                self._share[r["name"]] = (name, bar, pct)
        live = {r["name"]: r for r in rows}
        for key, (name, bar, pct) in self._share.items():
            r = live.get(key)
            share = r["share"] if r else 0.0
            bar.setValue(round(share * 10))
            pct.setText(f"{share:.0f} %")
            for w in (name, bar, pct):
                w.setEnabled(r is not None)
        sel = self.tree.currentItem().text(0) if self.tree.currentItem() else None
        self.tree.clear()
        for r in rows:
            it = QTreeWidgetItem([r["name"], r["activity"], r["scope"], r["cls"].upper(), f"{r['rate']:.0f} /s",
                                  r["queue"], r["state"]])
            it.setData(0, CHIP, source_chip(r["name"], tok))
            it.setForeground(3, QColor(tok[CLASS_TOKENS[r["cls"]]]))
            f = it.font(3)
            f.setBold(True)
            it.setFont(3, f)
            if r["scope"].startswith("LOCK"):
                it.setForeground(2, QColor(tok["blk_bridge_t"]))
                it.setFont(2, f)
            it.setToolTip(2, r["scope"])
            self.tree.addTopLevelItem(it)
            if r["name"] == sel:
                self.tree.setCurrentItem(it)
        # FPGA scan list
        active = getattr(link, "periodic_active", False)
        scan = getattr(link, "scan", None) if active else None
        addrs = scan[0] if scan else []
        owner = page.service.periodic_owner if page.service is not None else None
        if scan:
            self.scan_info.setText(tr("{0} / 16 slots · every {1} clk · {2}").format(
                len(addrs), f"{scan[1]:,}".replace(",", " "), owner.ip_name if owner else ""))
        else:
            self.scan_info.setText(tr("not running"))
        for i, lb in enumerate(self.slot_lbls):
            if i < len(addrs):
                lb.setText(f"{i}\n{page._reg_label(addrs[i])}")
                lb.setToolTip(hex32(addrs[i]))
                lb.setStyleSheet(f"background: {tok['blk_master']}; color: {tok['blk_master_t']}; "
                                 f"border: 1px solid {tok['blk_master_b']}; border-radius: 3px; font-size: 10px;")
            else:
                lb.setText(f"{i}\n{tr('free')}")
                lb.setToolTip("")
                lb.setStyleSheet(f"background: {tok['surface2']}; color: {tok['muted']}; "
                                 f"border: 1px dashed {tok['border']}; border-radius: 3px; font-size: 10px;")
        # locks
        cur = {it.data(0, ROLE) for it in self.locks.selectedItems()}
        self.locks.clear()
        for lk in page.arbiter.locks.values():
            it = QTreeWidgetItem([lk.label, lk.mode, lk.what()])
            it.setData(0, ROLE, lk.id)
            self.locks.addTopLevelItem(it)
            it.setSelected(lk.id in cur)
        if not page.arbiter.locks:
            it = QTreeWidgetItem([tr("no locks"), "", ""])
            it.setForeground(0, QColor(tok["muted"]))
            it.setFlags(Qt.ItemFlag.NoItemFlags)
            self.locks.addTopLevelItem(it)
        self._update_buttons()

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
