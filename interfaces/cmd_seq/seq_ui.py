#!/usr/bin/env python3
"""Command sequencer interface (cmd_seq): write and assemble programs, load them into I-mem,
run / step / stop, follow the PC in the source, registers, flags, errors and D-mem.

An AXIL Studio IP interface: AXIL Studio starts it from the UART-to-AXI Debug Bridge for a
command sequencer subsystem (register map "cmd_seq", see axil-interface.json). Every access
goes through the Debug Bridge's connection over the local service (axil_client.py).

Live updates: the window reads the card in "feeds" (status and registers, D-mem, the I-mem check;
the active block follows the status), each with its own switch and interval. A read that fails
does not stop them: by default the feed is retried more slowly and a banner says so (see
POLICIES); nothing pops up.
"""

import concurrent.futures
import csv
import html
import os
import re
import sys
import time

from PySide6.QtCore import QObject, QPoint, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QKeySequence, QShortcut, QTextCursor, QTextFormat
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTextEdit,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(1, os.path.join(os.path.dirname(HERE), "sdk"))      # axil_client when run from the repository

import asm_editor  # noqa: E402
import blocks_ui  # noqa: E402
import look  # noqa: E402
import seq_core as S  # noqa: E402
import seqasm as A  # noqa: E402
from axil_client import AxilClient, AxilError  # noqa: E402
from look import tr  # noqa: E402

TITLE = "Command sequencer"
MAX_DMEM_ROWS = 4096
REFRESH_MS = 250
TICK_MS = 50
RUN_TO_MAX_STEPS = 2000
DMEM_CLEAR_CHUNK = 64
NEW_PROGRAM = """; cmd_seq program
; Address names of the project: <INSTANCE>_<REGISTER> (e.g. UART0_PHY_CTRL),
; or .include "<project>_map.inc" (Address Map Editor: Assembler include).

        LDI   R1, 0
loop:   ADD   R1, 1
        STD   D[0], R1
        CMP   R1, 10
        BR    LO, loop
        END
"""

# the periodic reads: (key, name, where it shows, default interval in ms; 0: follows the status)
FEEDS = [("status", "Status and registers", "Debug view", REFRESH_MS),
         ("dmem", "Data memory", "While the Memory view is open", 1000),
         ("blocks", "Active block", "Blocks view: the block at the PC", 0),
         ("imem", "Device code check", "Is the loaded code still on the device", 2000)]
INTERVALS = [100, 250, 500, 1000, 2000, 5000]
# what a failed periodic read does
POLICIES = [("retry", "Keep retrying, slow down"), ("pause", "Pause that feed"),
            ("dialog", "Stop all and show a dialog")]
BACKOFF_MAX_MS = 8000
REG_COLUMNS = ["Hex", "Unsigned", "Signed", "Binary"]
# the views of the window, in the order of the toolbar
VIEWS = [("blocks", "Blocks"), ("code", "Code"), ("debug", "Debug"), ("memory", "Memory")]
HISTORY_MAX = 500
STATUS_OPS = [S.STATUS, S.ERR_CODE, S.ERR_PC, S.ERR_ADDR, S.IRQ_STAT, S.SNAP_CNT, S.TIMER, S.CTRL] + \
             [S.REG_BASE + 4 * i for i in range(16)]
IMEM_OPS = [S.IMEM_CNT, S.IMEM_SUM]
CONTROL_BITS = [(S.ERR_HALT, "ERR_HALT", "Stop on bus error"),
                (S.SNAP_EN, "SNAP_EN", "Double-buffered data memory"),
                (S.PT_WR_RUN, "PT_WR_RUN", "Host writes while running"),
                (S.IRQ_EN, "IRQ_EN", "Interrupt output")]


class Worker(QObject):
    """One worker thread for the requests to AXIL Studio; results come back on the GUI thread."""
    _done = Signal(object, object, object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._pool = concurrent.futures.ThreadPoolExecutor(max_workers=1)
        self._closed = False
        self.pending = 0
        self._done.connect(self._deliver)

    def _emit_done(self, fut, ok, err):
        if self._closed:
            return
        try:
            self._done.emit(fut, ok, err)
        except RuntimeError:
            pass

    def run(self, fn, ok=None, err=None):
        if self._closed:
            return
        self.pending += 1
        fut = self._pool.submit(fn)
        fut.add_done_callback(lambda f: self._emit_done(f, ok, err))

    def _deliver(self, fut, ok, err):
        self.pending -= 1
        if self._closed or fut.cancelled():
            return
        exc = fut.exception()
        if exc is not None:
            if err:
                err(exc)
        elif ok:
            ok(fut.result())

    def shutdown(self):
        self._closed = True
        self._pool.shutdown(wait=False, cancel_futures=True)


class Feed:
    """One periodic read: switch, interval, and its run of failed reads."""

    def __init__(self, key, name, hint, interval):
        self.key, self.name, self.hint = key, name, hint
        self.interval = interval
        self.enabled = True
        self.failures = 0
        self.paused = False              # paused after a failed read ("Pause that feed")
        self.due = 0.0

    def retry_ms(self):
        """Interval while reads fail: doubles with every failure, at least 1 s, at most 8 s."""
        base = max(self.interval or REFRESH_MS, 1000)
        return min(base * (1 << max(0, min(self.failures, 4) - 1)), BACKOFF_MAX_MS)


def interval_text(ms):
    return f"{ms} ms" if ms < 1000 else f"{ms / 1000:g} s"


def signed(v):
    return v - (1 << 32) if v & 0x80000000 else v


def binary(v):
    d = f"{v:032b}"
    return "_".join(d[i:i + 8] for i in range(0, 32, 8))


class Banner(QFrame):
    """A message under the header that does not block: a failed read (being retried or paused)
    or a failed action. Buttons: Retry now, Resume, ✕."""

    def __init__(self, owner):
        super().__init__()
        self.setObjectName("Banner")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 6, 8, 6)
        self.icon = look.label("⚠")
        self.text = look.label("", wrap=True)
        lay.addWidget(self.icon)
        lay.addWidget(self.text, 1)
        self.retry = look.button(tr("Retry now"), None, owner.retry_now)
        self.resume = look.button(tr("Resume"), None, owner.resume_feeds)
        close = QToolButton()
        close.setText("✕")
        close.setToolTip(tr("Hide until the next problem"))
        close.clicked.connect(owner.dismiss_banner)
        for w in (self.retry, self.resume, close):
            lay.addWidget(w)
        self.hide()

    def show_text(self, text, state="", retry=False, resume=False):
        self.text.setText(text)
        self.setProperty("state", state)
        look.repolish(self)
        self.retry.setVisible(retry)
        self.resume.setVisible(resume)
        self.show()


class LivePanel(QFrame):
    """The popup of the Live button: the master switch, one row per feed (switch, interval) and
    what a failed read does."""

    def __init__(self, owner):
        super().__init__(owner, Qt.WindowType.Popup)
        self.owner = owner
        self.setObjectName("Popup")
        self.setMinimumWidth(430)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)
        head = QHBoxLayout()
        head.addWidget(look.label(tr("Live updates"), "cardTitle"))
        head.addStretch(1)
        head.addWidget(owner.auto)
        lay.addLayout(head)
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(8)
        self.rows = {}
        for i, f in enumerate(owner.feeds.values()):
            name = look.label(tr(f.name))
            hint = look.label(tr(f.hint), "muted")
            col = QVBoxLayout()
            col.setSpacing(0)
            col.addWidget(name)
            col.addWidget(hint)
            grid.addLayout(col, i, 0)
            box = QComboBox()
            if f.interval:
                for ms in INTERVALS:
                    box.addItem(tr("every {0}").format(interval_text(ms)), ms)
                box.setCurrentIndex(max(0, box.findData(f.interval)))
                box.activated.connect(lambda _i, f=f, box=box: owner.set_feed(f.key, interval=box.currentData()))
            else:
                box.addItem(tr("with the status"))
                box.setEnabled(False)
            grid.addWidget(box, i, 1)
            sw = look.Switch()
            sw.setChecked(f.enabled)
            sw.toggled.connect(lambda on, f=f: owner.set_feed(f.key, enabled=on))
            grid.addWidget(sw, i, 2)
            self.rows[f.key] = (box, sw)
        grid.setColumnStretch(0, 1)
        lay.addLayout(grid)
        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet(f"color: {look.tokens().get('border', '#D3DAE6')}")
        lay.addWidget(sep)
        row = QHBoxLayout()
        row.addWidget(look.label(tr("On read error")))
        row.addStretch(1)
        self.policy = QComboBox()
        for key, text in POLICIES:
            self.policy.addItem(tr(text), key)
        self.policy.setCurrentIndex(max(0, self.policy.findData(owner.policy)))
        self.policy.activated.connect(lambda _i: owner.set_policy(self.policy.currentData()))
        row.addWidget(self.policy)
        lay.addLayout(row)

    def sync(self):
        for key, (box, sw) in self.rows.items():
            f = self.owner.feeds[key]
            sw.blockSignals(True)
            sw.setChecked(f.enabled)
            sw.blockSignals(False)
            if f.interval:
                box.setCurrentIndex(max(0, box.findData(f.interval)))


class ClearDialog(QDialog):
    """Clear D-mem: every word or a range, the value, and when to clear it by itself."""

    def __init__(self, parent, size, opts, snap):
        super().__init__(parent)
        self.setWindowTitle(tr("Clear data memory"))
        self.setObjectName("Page")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 14)
        lay.setSpacing(10)
        lay.addWidget(look.label(tr("Clear data memory"), "title"))
        self.all = QRadioButton(tr("All words ({0})").format(size))
        self.rng = QRadioButton(tr("Range"))
        self.all.setChecked(True)
        self.first, self.last = QSpinBox(), QSpinBox()
        for sp in (self.first, self.last):
            sp.setRange(0, size - 1)
        self.last.setValue(size - 1)
        lay.addWidget(self.all)
        lay.addLayout(look.hline(self.rng, self.first, look.label("–"), self.last))
        self.value = QLineEdit("0x00000000")
        lay.addLayout(look.hline(look.label(tr("Value")), self.value))
        self.on_load = QCheckBox(tr("Clear when loading a program"))
        self.on_reset = QCheckBox(tr("Clear on Reset"))
        self.on_load.setChecked(bool(opts.get("on_load")))
        self.on_reset.setChecked(bool(opts.get("on_reset")))
        lay.addWidget(self.on_load)
        lay.addWidget(self.on_reset)
        if snap:
            lay.addWidget(look.label(tr("SNAP_EN is on: only the bank the host sees is cleared."), "muted", wrap=True))
        self.err = look.label("", "muted")
        lay.addWidget(self.err)
        bb = QDialogButtonBox()
        bb.addButton(tr("Cancel"), QDialogButtonBox.ButtonRole.RejectRole)
        ok = bb.addButton(tr("Clear"), QDialogButtonBox.ButtonRole.AcceptRole)
        ok.setProperty("variant", "danger")
        bb.accepted.connect(self._accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        for w in (self.first, self.last):
            w.valueChanged.connect(lambda _v: self.rng.setChecked(True))

    def _accept(self):
        if self.result_value() is None:
            self.err.setText(tr("Not a number: {0}").format(self.value.text()))
            return
        self.accept()

    def result_value(self):
        try:
            return int(self.value.text().replace("_", ""), 0) & 0xFFFFFFFF
        except ValueError:
            return None

    def span(self):
        if self.all.isChecked():
            return 0, self.last.maximum() + 1
        a, b = sorted((self.first.value(), self.last.value()))
        return a, b - a + 1


class SeqWindow(QWidget):
    _event = Signal(dict)

    def __init__(self, client: AxilClient):
        super().__init__()
        self.client = client
        self.setObjectName("Page")
        self.resize(1240, 820)
        self.bus = Worker(self)
        self.imem_aw, self.dmem_aw = 9, 8         # from CAPS once read
        self.syms = {}                            # address map names (client.address_map)
        self.local_syms = {}                      # labels and .equ of the program
        self.prog, self.entry, self.pc_line = None, 0, {}
        self.card = None                          # (IMEM_CNT, IMEM_SUM) read from the card
        self.ctrl_bits = S.ERR_HALT
        self.last = None                          # last refresh: dict
        self.path = client.settings.get("program") or ""
        self._busy_op = False
        self._closing = False
        self._caps_text = ""
        self._gen = None                          # program generated by the block editor (blocks.Program)
        self._err_line = None
        self._err_text = ""
        self._io = []
        self.read_errors = 0
        self.last_ok = None                       # (time text, ms) of the last good read
        self._dismissed = False
        self._dmem_prev = {}
        live = dict(client.settings.get("live") or {})
        self.policy = live.get("policy") if live.get("policy") in dict(POLICIES) else "retry"
        self.feeds = {}
        for key, name, hint, ms in FEEDS:
            f = Feed(key, name, hint, ms)
            st = dict((live.get("feeds") or {}).get(key) or {})
            f.enabled = bool(st.get("on", True))
            if ms and st.get("ms") in INTERVALS:
                f.interval = st["ms"]
            self.feeds[key] = f
        cols = client.settings.get("reg_columns")
        self.reg_cols = [c for c in cols if c in REG_COLUMNS] if isinstance(cols, list) else list(REG_COLUMNS)
        self.dmem_opts = dict(client.settings.get("dmem_clear") or {})

        self.timer = QTimer(self)
        self.timer.setInterval(TICK_MS)
        self.timer.timeout.connect(self._tick)
        self.auto = look.Switch()
        self.auto.setToolTip(tr("Live updates on / off"))
        self.auto.setChecked(bool(live.get("on", False)))
        self.auto.toggled.connect(self._live_toggled)

        self.history = []                         # (time, event, pc, detail, kind)
        self._last_state = None
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addWidget(self._build_header())
        self.banner = Banner(self)
        outer.addWidget(self.banner)

        self.tabs = QTabWidget()                  # the views; switched from the toolbar
        self.tabs.setDocumentMode(True)
        self.tabs.tabBar().hide()
        outer.addWidget(self.tabs, 1)
        self.blocks = blocks_ui.BlocksTab()
        self.blocks.to_program.connect(self.from_blocks)
        self.blocks.path_changed.connect(lambda p: self._remember(blocks=p or None))
        self.blocks.want_program.connect(self.to_blocks)
        self.blocks.message.connect(self.say)
        self.tabs.addTab(self.blocks, tr("Blocks"))
        self.program_page = self._build_program_tab()
        self.tabs.addTab(self.program_page, tr("Code"))
        self.run_page = self._build_run_tab()
        self.tabs.addTab(self.run_page, tr("Debug"))
        self.dmem_page = self._build_dmem_tab()
        self.tabs.addTab(self.dmem_page, tr("Memory"))
        self._io.append(self.blocks.btn_run)
        self.tabs.currentChanged.connect(self._tab_changed)
        outer.addWidget(self._build_status_bar())
        self.live_panel = LivePanel(self)

        self._event.connect(self._on_event, Qt.ConnectionType.QueuedConnection)
        client.on_event = self._event.emit
        self._load_text()
        bpath = client.settings.get("blocks") or ""
        if bpath and os.path.isfile(bpath) and self.blocks.open_path(bpath, quiet=True):
            self.tabs.setCurrentWidget(self.blocks)
        elif self.path:
            self.tabs.setCurrentWidget(self.program_page)
        self._tab_changed(self.tabs.currentIndex())
        self._update_title()
        self._update_live_btn()
        self._on_connection()
        self._fetch_map()

    # ================================================================ header
    def _build_header(self):
        """The toolbar: name and address, the views, run control, live updates."""
        bar = QFrame()
        bar.setObjectName("Toolbar")
        row = QHBoxLayout(bar)
        row.setContentsMargins(14, 7, 10, 7)
        row.setSpacing(6)
        row.addWidget(look.label(tr(TITLE), "title"))
        self.ip_lbl = look.label("", "muted")
        self.ip_lbl.setFont(look.mono_font(-1))
        row.addWidget(self.ip_lbl)
        row.addSpacing(14)
        self.view_btns = {}
        self.view_group = QButtonGroup(self)
        group = QFrame()
        group.setObjectName("ViewGroup")
        gl = QHBoxLayout(group)
        gl.setContentsMargins(2, 2, 2, 2)
        gl.setSpacing(2)
        for i, (key, text) in enumerate(VIEWS):
            b = QPushButton(tr(text))
            b.setProperty("view", key)
            b.setCheckable(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _c=False, i=i: self.tabs.setCurrentIndex(i))
            self.view_group.addButton(b)
            self.view_btns[key] = b
            gl.addWidget(b)
        row.addWidget(group)
        row.addStretch(1)
        # one button for Run and Pause: the core either runs or not
        self.run_btn = look.button("", "go", self.run_or_pause)
        self.run_btn.setMinimumWidth(92)
        self.step_btn = look.button(tr("Step"), None, lambda: self.pulse(S.STEP),
                                    tr("Run one instruction (while the core is not running)"))
        self.reset_btn = look.button(tr("Reset"), "dangerText", lambda: self.pulse(S.RESET),
                                     tr("Core to IDLE, R0–R15 cleared"))
        self._io += [self.run_btn, self.step_btn, self.reset_btn]
        for b in (self.run_btn, self.step_btn, self.reset_btn):
            row.addWidget(b)
        self._update_run_btn()
        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.VLine)
        sep.setStyleSheet(f"color: {look.tokens().get('border', '#D3DAE6')}")
        row.addSpacing(4)
        row.addWidget(sep)
        row.addSpacing(4)
        self.live_btn = QToolButton()
        self.live_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.live_btn.clicked.connect(self.show_live_panel)
        row.addWidget(self.live_btn)
        more = QMenu(self)
        more.addAction(tr("Refresh now"), lambda: self.refresh())
        more.addAction(tr("Show in Debug Bridge"), lambda: self.show_in_bridge())
        self.more_btn = blocks_ui.menu_button("⋯", more)
        self.more_btn.setText("⋯")
        self.more_btn.setToolTip(tr("More"))
        row.addWidget(self.more_btn)
        return bar

    def _build_status_bar(self):
        """Connection, core state, PC, is the device's code this code, messages, last read."""
        bar = QFrame()
        bar.setObjectName("StatusBar")
        row = QHBoxLayout(bar)
        row.setContentsMargins(12, 3, 12, 3)
        row.setSpacing(18)
        self.conn_pill = look.StatusItem()
        self.state_pill = look.StatusItem()
        self.card_pill = look.StatusItem()
        self.msg = QLabel("")
        self.read_lbl = QLabel("")
        for w in (self.conn_pill, self.state_pill, self.card_pill):
            row.addWidget(w)
        row.addWidget(self.msg, 1)
        row.addWidget(self.read_lbl)
        return bar

    def _state(self):
        return self.last["status"].state if self.last else None

    def _update_run_btn(self):
        running = self._state() == "RUNNING"
        if running:
            self.run_btn.setText("❚❚  " + tr("Pause"))
            self.run_btn.setProperty("variant", "warn")
            self.run_btn.setToolTip(tr("Pause at the next instruction"))
        else:
            self.run_btn.setText("▶  " + (tr("Continue") if self._state() == "PAUSED" else tr("Run")))
            self.run_btn.setProperty("variant", "go")
            self.run_btn.setToolTip(tr("Start at ENTRY, or continue when paused"))
        look.repolish(self.run_btn)
        on = self.connected and not self._busy_op
        self.step_btn.setEnabled(on and not running)
        if hasattr(self, "run_to_btn"):
            self.run_to_btn.setEnabled(on and not running)

    def run_or_pause(self):
        self.pulse(S.STOP if self._state() == "RUNNING" else S.RUN)

    def show_live_panel(self):
        self.live_panel.sync()
        self.live_panel.adjustSize()
        pos = self.live_btn.mapToGlobal(QPoint(self.live_btn.width(), self.live_btn.height() + 4))
        self.live_panel.move(pos.x() - self.live_panel.width(), pos.y())
        self.live_panel.show()

    def _update_live_btn(self):
        failing = [f for f in self.feeds.values() if f.failures or f.paused]
        if not self.auto.isChecked():
            text, state = "○  " + tr("Live off"), ""
        elif failing:
            text, state = "●  " + tr("Live · retrying"), "warn"
        else:
            text, state = "●  " + tr("Live"), "on"
        self.live_btn.setText(text + "  ▾")
        self.live_btn.setProperty("state", state)
        self.live_btn.setToolTip(tr("Live updates: what is read periodically, how often, and what a failed read does"))
        look.repolish(self.live_btn)

    def _live_toggled(self, on):
        if on:
            for f in self.feeds.values():
                f.due = 0.0
            self.timer.start()
        else:
            self.timer.stop()
        self._save_live()
        self._update_live_btn()

    def set_feed(self, key, enabled=None, interval=None):
        f = self.feeds[key]
        if enabled is not None:
            f.enabled = enabled
            f.paused = False
            f.failures = 0
        if interval is not None:
            f.interval = interval
        f.due = 0.0
        if key == "dmem":
            self.dmem_live.blockSignals(True)
            self.dmem_live.setChecked(f.enabled)
            self.dmem_live.blockSignals(False)
        if key == "blocks" and not f.enabled:
            self.blocks.canvas.set_active(None)
        self._save_live()
        self._update_banner()
        self._update_live_btn()

    def set_policy(self, policy):
        self.policy = policy
        self._save_live()

    def _save_live(self):
        self._remember(live={"on": self.auto.isChecked(), "policy": self.policy,
                             "feeds": {k: {"on": f.enabled, "ms": f.interval} for k, f in self.feeds.items()}})

    # ================================================================ AXIL Studio
    @property
    def ip(self):
        return self.client.ip

    @property
    def ip_name(self):
        return self.ip.get("name", "")

    @property
    def base(self):
        return int(self.ip.get("base", 0))

    @property
    def connected(self):
        return self.client.connected

    def _on_event(self, ev):
        kind = ev.get("event")
        if kind == "connection":
            self._on_connection()
        elif kind == "ip":
            self._update_title()
            self._fetch_map()
        elif kind == "ip_removed":
            QMessageBox.warning(self, tr(TITLE), tr("{0} is no longer in the address map").format(self.ip_name))
            self.close()
        elif kind == "theme":
            look.apply(QApplication.instance(), ev.get("theme"))
            self.editor.highlighter.restyle()
            self._highlight()
        elif kind == "settings":
            st = dict(ev.get("settings") or {})
            self.client.settings = st
            new_path = st.get("program") or ""
            if new_path and os.path.isfile(new_path) and not self.editor.document().isModified():
                self.path = new_path
                self._load_text()
                self.assemble()
                if self.connected:
                    self.refresh()
        elif kind == "raise":
            self.showNormal()
            self.raise_()
            self.activateWindow()
        elif kind == "closing":
            self._closing = True
            self.close()

    def _update_title(self):
        self.ip_lbl.setText(f"{self.ip_name} · 0x{self.base:08X}")
        self.ip_lbl.setToolTip(self._caps_text)
        self.setWindowTitle(f"{self.ip_name} — {tr(TITLE)}")

    def _on_connection(self):
        if self.connected:
            self.conn_pill.set("● " + tr("Connected"), "ok")
            self.read_caps()
        else:
            self.conn_pill.set("● " + tr("Not connected"), "")
        self._update_controls()

    def _update_controls(self):
        on = self.connected and not self._busy_op
        for b in self._io:
            b.setEnabled(on)
        self._update_run_btn()

    def _fetch_map(self):
        """Address map names for the assembler (AXIL Studio 0.1.28+)."""
        def ok(entries):
            self.syms = S.symbols(entries)
            self.blocks.set_map(entries, self.ip_name)
            self._fill_symbols()
            if self.path and self.prog is None and not self.editor.document().isModified():
                self.assemble()

        def fail(exc):
            self.syms = {}
            self.say(tr("Address names: not available ({0})").format(exc))
        self.bus.run(self.client.address_map, ok, fail)

    def _call(self, fn, ok=None, what=None, fail=None):
        """Run a request on the worker; a failure goes to `fail`, else the banner (never a
        dialog, unless the read error policy says so)."""
        if not self.connected:
            self.say(tr("Not connected"))
            return

        def failed(exc):
            self._busy_op = False
            self._update_controls()
            if isinstance(exc, AxilError) and exc.code == "closed":
                return
            if fail is not None:
                fail(exc)
            else:
                self.action_failed(what or tr(TITLE), exc)
        self.bus.run(fn, ok, failed)

    def action_failed(self, what, exc):
        self.say(f"{what}: {exc}")
        self.log_event(what, None, str(exc), "err")
        if self.policy == "dialog":
            QMessageBox.critical(self, what, str(exc))
            return
        self._dismissed = False
        self.banner.show_text(f"{what}: {exc}", "err")

    def say(self, text):
        self.msg.setText(text)

    def show_in_bridge(self, reg=None):
        self.bus.run(lambda: self.client.show_register(reg))

    def closeEvent(self, ev):
        self.timer.stop()
        if self.editor.document().isModified() and not self._closing:
            if not look.confirm(self, tr(TITLE), tr("The program has unsaved changes. Close anyway?"), tr("Close")):
                ev.ignore()
                return
        if self.blocks.modified and not self._closing:
            if not look.confirm(self, tr(TITLE), tr("The block program has unsaved changes. Close anyway?"), tr("Close")):
                ev.ignore()
                return
        self.live_panel.hide()
        self.client.on_event = lambda ev: None
        super().closeEvent(ev)

    def _tab_changed(self, i):
        key = VIEWS[i][0] if 0 <= i < len(VIEWS) else None
        if key in self.view_btns:
            self.view_btns[key].setChecked(True)
        if self.tabs.widget(i) is self.dmem_page:
            self.refresh(quiet=True)

    # ================================================================ program tab
    def _build_program_tab(self):
        page = QWidget()
        page.setObjectName("Page")
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.editor = asm_editor.CodeEditor()
        self.editor.setFrameShape(QFrame.Shape.NoFrame)
        self.editor.textChanged.connect(self._text_changed)
        self.editor.cursorPositionChanged.connect(self._update_status_bar)
        self.editor.gutter_line.connect(lambda no: self.editor.goto_line(no))
        self.find_bar = asm_editor.FindBar(self.editor)
        file_menu = QMenu(self)
        file_menu.addAction(tr("New"), self.new_program)
        file_menu.addAction(tr("Open…"), self.open_program)
        file_menu.addSeparator()
        file_menu.addAction(tr("Save"), self.save_program).setShortcut(QKeySequence.StandardKey.Save)
        file_menu.addAction(tr("Save as…"), self.save_program_as)
        edit_menu = QMenu(self)
        ed = self.editor
        for entry in ((tr("Undo"), ed.undo, QKeySequence.StandardKey.Undo),
                      (tr("Redo"), ed.redo, QKeySequence.StandardKey.Redo), None,
                      (tr("Cut"), ed.cut, QKeySequence.StandardKey.Cut),
                      (tr("Copy"), ed.copy, QKeySequence.StandardKey.Copy),
                      (tr("Paste"), ed.paste, QKeySequence.StandardKey.Paste), None,
                      (tr("Find"), self.find_bar.open, QKeySequence.StandardKey.Find),
                      (tr("Comment / uncomment lines"), self.toggle_comment, "Ctrl+/")):
            if entry is None:
                edit_menu.addSeparator()
                continue
            a = edit_menu.addAction(entry[0], entry[1])
            a.setShortcut(QKeySequence(entry[2]))
            a.setShortcutContext(Qt.ShortcutContext.WidgetShortcut)
        self.file_lbl = QLabel("")
        self.file_lbl.setFont(look.mono_font(-1))
        self.load_btn = look.button(tr("Load"), None, self.load,
                                    tr("Stop the sequencer, write the code into the device and check it"))
        self.load_run_btn = look.button(tr("Load & Run").replace("&", "&&"), "primary", lambda: self.load(run=True),
                                        tr("Write the code into the device and start it"))
        self.run_to_btn = look.button(tr("Run to Cursor"), None, self.run_to_line,
                                      tr("Step until the PC reaches the instruction of the cursor line (while the core is not running)"))
        self.follow = look.Switch(tr("Follow PC"))
        self.follow.setToolTip(tr("Keep the line of the PC in view while the core runs"))
        self.follow.setChecked(self.client.settings.get("follow_pc", True) is not False)
        self.follow.toggled.connect(lambda on: self._remember(follow_pc=on))
        self._io += [self.load_btn, self.load_run_btn, self.run_to_btn]
        bar = QFrame()
        bar.setObjectName("PanelHead")
        bar.setLayout(look.hline(
            self.file_lbl, "stretch", blocks_ui.menu_button(tr("File"), file_menu),
            blocks_ui.menu_button(tr("Edit"), edit_menu), 10, self.follow, 4, self.run_to_btn, 10,
            look.button(tr("Send to Blocks") + "  →", None, self.to_blocks, tr("Open this code as blocks in the Blocks view")),
            look.button(tr("Assemble"), None, self.assemble, tr("Assemble the code and list the problems, without touching the device (F7)")),
            self.load_btn, self.load_run_btn, stretch=False))
        bar.layout().setContentsMargins(12, 5, 8, 5)
        lay.addWidget(bar)

        split = QSplitter(Qt.Orientation.Horizontal)
        split.setObjectName("Flat")
        split.setHandleWidth(1)
        left = QFrame()
        left.setObjectName("Panel")
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 0, 0)
        ll.setSpacing(0)
        ll.addWidget(self.find_bar)
        ll.addWidget(self.editor, 1)
        # problems: under the editor, only while there are some
        self.problems_box = QFrame()
        self.problems_box.setObjectName("PanelFoot")
        pl = QVBoxLayout(self.problems_box)
        pl.setContentsMargins(12, 6, 12, 6)
        pl.setSpacing(4)
        self.problems_title = look.label("", "section")
        pl.addWidget(self.problems_title)
        self.problems = QListWidget()
        self.problems.setObjectName("FlatTable")
        self.problems.itemClicked.connect(lambda it: self.editor.goto_line(it.data(Qt.ItemDataRole.UserRole) or 1))
        pl.addWidget(self.problems)
        self.problems_box.hide()
        ll.addWidget(self.problems_box)
        self.status_bar = look.label("", "muted")
        self.status_bar.setObjectName("EditorStatus")
        self.status_bar.setContentsMargins(12, 4, 12, 4)
        ll.addWidget(self.status_bar)
        split.addWidget(left)

        # side: the names the code can use, and what the device receives
        self.side = QTabWidget()
        self.side.setObjectName("Side")
        self.side.setDocumentMode(True)
        sym = QWidget()
        sl = QVBoxLayout(sym)
        sl.setContentsMargins(8, 8, 8, 6)
        sl.setSpacing(6)
        self.sym_filter = QLineEdit()
        self.sym_filter.setPlaceholderText(tr("Filter names"))
        self.sym_filter.setClearButtonEnabled(True)
        self.sym_filter.textChanged.connect(self._filter_symbols)
        sl.addWidget(self.sym_filter)
        self.sym_table = self._flat_table([tr("Name"), tr("Kind"), tr("Value")])
        self.sym_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.sym_table.cellDoubleClicked.connect(
            lambda r, _c: self.editor.insert_word(self.sym_table.item(r, 0).text()))
        sl.addWidget(self.sym_table, 1)
        self.sym_lbl = look.label(tr("Labels, constants and the register names of the project. "
                                     "Double-click to insert at the cursor."), "muted", wrap=True)
        sl.addWidget(self.sym_lbl)
        self.side.addTab(sym, tr("Names"))
        mc = QWidget()
        ml = QVBoxLayout(mc)
        ml.setContentsMargins(8, 8, 8, 6)
        ml.setSpacing(6)
        self.listing = self._flat_table([tr("Address"), tr("Line"), tr("Machine word"), tr("Instruction")])
        self.listing.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.listing.cellDoubleClicked.connect(self._goto_listing)
        ml.addWidget(self.listing, 1)
        ml.addWidget(look.label(tr("What Load writes into the device: one 64-bit word per instruction, "
                                   "at its address. Double-click a row to go to its line."), "muted", wrap=True))
        self.side.addTab(mc, tr("Machine code"))
        split.addWidget(self.side)
        split.setSizes([800, 440])
        split.setStretchFactor(0, 1)
        lay.addWidget(split, 1)
        for keys in ("F5", "F7"):
            sc = QShortcut(QKeySequence(keys), page, self.assemble)
            sc.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        for keys, slot in ((QKeySequence.StandardKey.Save, self.save_program),
                           (QKeySequence.StandardKey.Find, self.find_bar.open),
                           (QKeySequence("Ctrl+/"), self.toggle_comment)):
            sc = QShortcut(QKeySequence(keys), page, slot)
            sc.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        return page

    @staticmethod
    def _flat_table(headers):
        t = QTableWidget(0, len(headers))
        t.setObjectName("FlatTable")
        t.setHorizontalHeaderLabels(headers)
        t.verticalHeader().hide()
        t.setShowGrid(False)
        t.setAlternatingRowColors(True)
        t.verticalHeader().setDefaultSectionSize(24)
        t.setFont(look.mono_font(-1))
        t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        t.horizontalHeader().setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        return t

    def toggle_comment(self):
        """; at the start of the selected lines (removed when every line has one)."""
        cur = self.editor.textCursor()
        doc = self.editor.document()
        first = doc.findBlock(cur.selectionStart()).blockNumber()
        last = doc.findBlock(max(cur.selectionStart(), cur.selectionEnd() - (1 if cur.hasSelection() else 0))).blockNumber()
        blocks = [doc.findBlockByNumber(i) for i in range(first, last + 1)]
        off = all(b.text().lstrip().startswith(";") or not b.text().strip() for b in blocks)
        cur.beginEditBlock()
        for b in blocks:
            c = QTextCursor(b)
            if off:
                i = b.text().find(";")
                if i >= 0:
                    c.setPosition(b.position() + i)
                    c.movePosition(QTextCursor.MoveOperation.Right, QTextCursor.MoveMode.KeepAnchor,
                                   2 if b.text()[i + 1:i + 2] == " " else 1)
                    c.removeSelectedText()
            elif b.text().strip():
                c.insertText("; ")
        cur.endEditBlock()

    def _load_text(self):
        text = NEW_PROGRAM
        if self.path:
            try:
                with open(self.path, encoding="utf-8") as fh:
                    text = fh.read()
            except OSError as exc:
                self.say(tr("Cannot read {0}: {1}").format(self.path, exc.strerror))
                self.path = ""
        self.editor.setPlainText(text)
        self.editor.document().setModified(False)
        self._file_text()

    def _file_text(self):
        name = os.path.basename(self.path) if self.path else tr("untitled") + ".s"
        unsaved = self.editor.document().isModified() or not self.path
        self.file_lbl.setText(f"<span style='color:{look.tokens().get('muted', '#5A6475')}'>{html.escape(name)}</span>" +
                              ("&nbsp;<span style='color:#F79009'>●</span>" if unsaved else ""))
        self.file_lbl.setToolTip((self.path or tr("(not saved)")) + ("\n" + tr("Unsaved changes") if unsaved else ""))

    def _text_changed(self):
        self._file_text()
        if self.prog is not None:
            self.prog = None
            self._update_card_pill()
        self._update_status_bar()

    def _update_status_bar(self):
        cur = self.editor.textCursor()
        parts = [tr("Ln {0}, Col {1}").format(cur.blockNumber() + 1, cur.positionInBlock() + 1)]
        if self._err_text:
            parts.append("✖ " + tr("Error on line {0}").format(self._err_line) if self._err_line else "✖ " + tr("Error"))
        elif self.prog is None:
            parts.append(tr("Changed: assemble again (F7)"))
        else:
            parts.append(tr("{0} instructions · checksum 0x{1:08X} · ENTRY {2}").format(
                len(self.prog), A.imem_sum(self.prog), self.entry))
            if self.card is not None:
                cnt, total = self.card
                same = cnt == len(self.prog) and total == A.imem_sum(self.prog)
                parts.append(tr("Device code up to date") if same else tr("Device code differs"))
        self.status_bar.setText("   ·   ".join(parts))

    def new_program(self):
        if self.editor.document().isModified() and not look.confirm(
                self, tr(TITLE), tr("Discard the unsaved changes?"), tr("Discard")):
            return
        self.path = ""
        self.editor.setPlainText(NEW_PROGRAM)
        self.editor.document().setModified(False)
        self._file_text()

    def open_program(self):
        if self.editor.document().isModified() and not look.confirm(
                self, tr(TITLE), tr("Discard the unsaved changes?"), tr("Discard")):
            return
        path, _ = QFileDialog.getOpenFileName(self, tr("Open program"), os.path.dirname(self.path or ""),
                                              tr("Sequencer program (*.s *.asm);;All files (*)"))
        if path:
            self.path = path
            self._load_text()
            self._remember()

    def save_program(self):
        if not self.path:
            return self.save_program_as()
        try:
            with open(self.path, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(self.editor.toPlainText())
        except OSError as exc:
            QMessageBox.critical(self, tr(TITLE), str(exc))
            return False
        self.editor.document().setModified(False)
        self._file_text()
        self._remember()
        return True

    def save_program_as(self):
        path, _ = QFileDialog.getSaveFileName(self, tr("Save program"), self.path or f"{self.ip_name.lower()}.s",
                                              tr("Sequencer program (*.s *.asm)"))
        if not path:
            return False
        self.path = path
        return self.save_program()

    def _remember(self, **extra):
        """The program file, the last loaded program and the window's choices are kept in the
        project (per sequencer)."""
        vals = {"program": self.path or None}
        vals.update(extra)
        if any(self.client.settings.get(k) != v for k, v in vals.items()):
            self.client.settings.update(vals)
            self.bus.run(lambda: self.client.set_settings(**vals))

    def assemble(self):
        base_dir = os.path.dirname(self.path) if self.path else os.getcwd()
        text = self.editor.toPlainText()
        asm = A.Assembler(self.imem_aw, self.dmem_aw, dict(self.syms), base_dir)
        try:
            prog, entry = asm.parse(text)
        except A.AsmError as exc:
            self.prog = None
            self.listing.setRowCount(0)
            self._mark_error(str(exc))
            self._update_card_pill()
            return False
        self.prog, self.entry, self.pc_line = prog, entry, asm.pc_line
        self.local_syms = {k: v for k, v in asm.syms.items() if k not in self.syms}
        self.listing.setRowCount(len(self.prog))
        for i, (pc, w, raw) in enumerate(self.prog):
            no = asm.pc_line.get(pc)
            for c, t in enumerate((str(pc), str(no or ""), f"{w >> 32:08X}_{w & 0xFFFFFFFF:08X}", A.disasm(w))):
                self.listing.setItem(i, c, QTableWidgetItem(t))
        self.listing.resizeColumnsToContents()
        self.entry_spin.setValue(self.entry)
        self._mark_error(None)
        self._fill_symbols()
        self._update_card_pill()
        self._highlight()
        return True

    def _mark_error(self, text):
        self._err_line = None
        self._err_text = text or ""
        self.problems.clear()
        if text:
            m = re.match(r"line (\d+)", text)
            if m:
                self._err_line = int(m.group(1))
            it = QListWidgetItem("✖  " + text)
            it.setData(Qt.ItemDataRole.UserRole, self._err_line)
            it.setForeground(look.color("danger"))
            self.problems.addItem(it)
        n = self.problems.count()
        self.problems.setFixedHeight(min(4, max(1, n)) * 24 + 4)
        self.problems_title.setText(tr("Problems").upper() + f" · {n}")
        self.problems_box.setVisible(bool(n))
        self._highlight()
        self._update_status_bar()

    def _fill_symbols(self):
        """Labels and constants of the program, then the names of the address map."""
        rows = []
        labels = set(re.findall(r"^\s*([A-Za-z_]\w*)\s*:", self.editor.toPlainText(), re.MULTILINE))
        for name, v in sorted(self.local_syms.items(), key=lambda kv: (kv[0] not in labels, kv[1])):
            rows.append((name, tr("label") if name in labels else tr("constant"), f"{v}" if name in labels else f"0x{v:X}"))
        for name, v in sorted(self.syms.items()):
            kind = tr("field") if name.endswith(("_SHIFT", "_MASK")) else tr("base") if name.endswith("_BASE") else tr("register")
            rows.append((name, kind, f"{v}" if name.endswith("_SHIFT") else f"0x{v:08X}"))
        self.sym_table.setRowCount(len(rows))
        for i, r in enumerate(rows):
            for c, t in enumerate(r):
                self.sym_table.setItem(i, c, QTableWidgetItem(t))
        self.sym_table.resizeColumnToContents(1)
        self.sym_table.resizeColumnToContents(2)
        self._filter_symbols(self.sym_filter.text())

    def _filter_symbols(self, text):
        q = text.strip().lower()
        for i in range(self.sym_table.rowCount()):
            self.sym_table.setRowHidden(i, bool(q) and q not in self.sym_table.item(i, 0).text().lower())

    def _goto_listing(self, row, _col):
        if self.prog and 0 <= row < len(self.prog):
            no = self.pc_line.get(self.prog[row][0])
            if no:
                self.editor.goto_line(no)

    def _goto_line(self, no):
        if no:
            self.editor.goto_line(no)

    def _highlight(self):
        """PC line (from the last refresh) and the assembler error line."""
        sels = []
        t = look.tokens()

        def add(no, color):
            if not no:
                return
            sel = QTextEdit.ExtraSelection()
            sel.format.setBackground(QColor(color))
            sel.format.setProperty(QTextFormat.Property.FullWidthSelection, True)
            sel.cursor = QTextCursor(self.editor.document().findBlockByNumber(no - 1))
            sels.append(sel)
        pc_no = None
        if self.last and self.prog is not None and self.last["status"].state in ("PAUSED", "RUNNING", "ERROR", "DONE"):
            pc = self.last["status"].pc
            pc_no = self.pc_line.get(pc)
            dark = QColor(t.get("bg", "#F2F4F8")).lightness() < 128
            add(pc_no, "#4A4320" if dark else "#FFF6D6")
            for r in range(self.listing.rowCount()):
                hit = self.prog[r][0] == pc if r < len(self.prog) else False
                for c in range(4):
                    cell = self.listing.item(r, c)
                    if cell is not None:
                        cell.setBackground(QColor(t.get("selection", "#CCD6E7")) if hit else QColor(0, 0, 0, 0))
        add(self._err_line, "#F6C6C6")
        self.editor.setExtraSelections(sels)
        self.editor.set_marks(pc_no, self._err_line)
        if pc_no and self.follow.isChecked():
            self._follow_line(pc_no)

    def _follow_line(self, no):
        """Scroll the editor so that line `no` is in view (the cursor stays where it is)."""
        ed = self.editor
        first = ed.firstVisibleBlock().blockNumber()
        lines = max(1, ed.viewport().height() // max(1, ed.fontMetrics().lineSpacing()))
        if not first <= no - 1 < first + lines - 1:
            ed.verticalScrollBar().setValue(max(0, no - 1 - lines // 3))

    def _update_card_pill(self):
        if self.card is None:
            self.card_pill.set("", "")
        else:
            cnt, total = self.card
            if self.prog is None:
                self.card_pill.set(tr("Device: {0} instructions").format(cnt), "")
            elif cnt == len(self.prog) and total == A.imem_sum(self.prog):
                self.card_pill.set(tr("Device code ✓ up to date"), "ok")
            else:
                self.card_pill.set(tr("Device code differs from this code"), "warn")
        self._update_status_bar()

    # ---------------------------------------------------------------- loading
    def load(self, run=False):
        if self.prog is None and not self.assemble():
            self.tabs.setCurrentWidget(self.program_page)
            return
        if self.editor.document().isModified() and self.path:
            self.save_program()
        prog, entry = self.prog, self.entry_spin.value()
        batches = S.load_batches(prog, self.ctrl_bits)
        if self.dmem_opts.get("on_load"):
            batches[-1:-1] = self.dmem_clear_batches(0, 1 << self.dmem_aw, int(self.dmem_opts.get("value", 0)))
        self._busy_op = True
        self._update_controls()
        self.say(tr("Loading {0} instructions…").format(len(prog)))

        def job():
            # only the sequencer's own registers (IMEM/DMEM ports, CTRL ...) are kept from the others:
            # the Debug Bridge and the other interfaces still reach the rest of the board meanwhile
            lock = self.client.lock(scope=self.client.ip["name"], label=tr("Program load"))
            try:
                res = None
                for b in batches:
                    res = self.client.batch(b, quiet=True)
                cnt, total, st = res
                errs = S.verify_load(prog, cnt, total, st)
                if not errs:
                    self.client.batch([("write", S.ENTRY, entry)] +
                                      ([("write", S.CTRL, self.ctrl_bits | S.RUN)] if run else []))
                return cnt, total, errs
            finally:
                self.client.unlock(lock)

        def ok(r):
            cnt, total, errs = r
            self._busy_op = False
            self._update_controls()
            self.card = (cnt, total)
            self._update_card_pill()
            if errs:
                QMessageBox.warning(self, tr("Load"), tr("The program was not loaded correctly:\n{0}\n\nLoad it again.").format("\n".join(errs)))
                self.say(tr("Load failed"))
                self.log_event(tr("Load failed"), None, "; ".join(errs), "err")
                return
            self._remember(loaded_sum=total, loaded_cnt=cnt)
            self.log_event(tr("Loaded"), None, tr("{0} · {1} instructions · checksum 0x{2:08X}").format(
                os.path.basename(self.path) or tr("untitled"), cnt, total), "ok")
            self.say(tr("Loaded: {0} instructions, checksum 0x{1:08X} checked").format(cnt, total) +
                     (tr(" · running") if run else ""))
            self.refresh()
            if run:
                self.auto.setChecked(True)
        self._call(job, ok, tr("Load"))

    # ================================================================ run tab
    def _build_run_tab(self):
        page = QWidget()
        page.setObjectName("Page")
        lay = QHBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        split = QSplitter(Qt.Orientation.Horizontal)
        split.setObjectName("Flat")
        split.setHandleWidth(1)

        # ---- left: the core and its control bits
        left = QFrame()
        left.setObjectName("Panel")
        col = QVBoxLayout(left)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)
        head = QFrame()
        head.setObjectName("PanelHead")
        hl = QHBoxLayout(head)
        hl.setContentsMargins(14, 8, 12, 8)
        hl.addWidget(look.label(tr("Core").upper(), "section"))
        hl.addStretch(1)
        self.core_badge = look.Pill("")
        hl.addWidget(self.core_badge)
        col.addWidget(head)
        body = QWidget()
        g = QGridLayout(body)
        g.setContentsMargins(14, 10, 14, 12)
        g.setHorizontalSpacing(16)
        g.setVerticalSpacing(5)
        self.st_vals = {}
        row = 0
        groups = ((tr("Execution"), (("state", tr("State")), ("pc", "PC"), ("line", tr("Source")), ("flags", tr("Flags")))),
                  (tr("Bus error"), (("err", tr("Error")), ("err_pc", "ERR_PC"), ("err_addr", "ERR_ADDR"))),
                  (tr("Counters"), (("irq", "IRQ_STAT"), ("snap", "SNAP_CNT"), ("timer", "TIMER"),
                                    ("drain", tr("Lower bus")))))
        for gi, (title, items) in enumerate(groups):
            if gi:
                g.setRowMinimumHeight(row, 10)
                row += 1
            cap = look.label(title)
            f = cap.font()
            f.setBold(True)
            cap.setFont(f)
            g.addWidget(cap, row, 0, 1, 2)
            row += 1
            for k, label in items:
                g.addWidget(look.label(label, "muted"), row, 0)
                v = QLabel("—")
                v.setFont(look.mono_font())
                v.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
                g.addWidget(v, row, 1)
                self.st_vals[k] = v
                row += 1
        g.setColumnStretch(1, 1)
        g.setRowMinimumHeight(row, 8)
        b_irq = look.button(tr("Clear IRQ_STAT"), None, lambda: self._write([(S.IRQ_STAT, 7)], self.refresh))
        self._io.append(b_irq)
        g.addWidget(b_irq, row + 1, 0, 1, 2, Qt.AlignmentFlag.AlignLeft)
        col.addWidget(body)

        chead = QFrame()
        chead.setObjectName("PanelHead")
        chead.setProperty("top", True)
        chl = QHBoxLayout(chead)
        chl.setContentsMargins(14, 8, 12, 8)
        chl.addWidget(look.label(tr("Control").upper() + " · CTRL", "section"))
        col.addWidget(chead)
        ctl = QWidget()
        cl = QVBoxLayout(ctl)
        cl.setContentsMargins(14, 10, 14, 10)
        cl.setSpacing(10)
        self.entry_spin = QSpinBox()
        self.entry_spin.setRange(0, (1 << 16) - 1)
        self.entry_spin.setToolTip(tr("ENTRY: where Run starts"))
        self.entry_spin.setFont(look.mono_font())
        cl.addLayout(look.hline(look.label(tr("Start address (ENTRY)")), "stretch", self.entry_spin, stretch=False))
        self.bit_boxes = {}
        for bit, name, desc in CONTROL_BITS:
            sw = look.Switch()
            sw.setChecked(bool(self.ctrl_bits & bit))
            sw.toggled.connect(self._bits_changed)
            self.bit_boxes[bit] = sw
            self._io.append(sw)
            txt = QVBoxLayout()
            txt.setSpacing(0)
            nm = QLabel(f"{name} <span style='color:{look.tokens().get('muted', '#5A6475')}'>[{bit.bit_length() - 1}]</span>")
            nm.setFont(look.mono_font())
            txt.addWidget(nm)
            txt.addWidget(look.label(tr(desc), "muted"))
            r = QHBoxLayout()
            r.addLayout(txt, 1)
            r.addWidget(sw)
            cl.addLayout(r)
        col.addWidget(ctl)
        col.addStretch(1)
        left.setMinimumWidth(320)
        split.addWidget(left)

        # ---- right: registers above the history
        rc = QFrame()
        rc.setObjectName("Panel")
        rl = QVBoxLayout(rc)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(0)
        rhead = QFrame()
        rhead.setObjectName("PanelHead")
        rh = QHBoxLayout(rhead)
        rh.setContentsMargins(14, 5, 8, 5)
        rh.addWidget(look.label(tr("Registers").upper(), "section"))
        rh.addStretch(1)
        self.col_menu = QMenu(self)
        for c in REG_COLUMNS:
            a = self.col_menu.addAction(tr(c))
            a.setCheckable(True)
            a.setChecked(c in self.reg_cols)
            a.setData(c)
            a.toggled.connect(self._columns_changed)
        cols_btn = blocks_ui.menu_button(tr("Columns"), self.col_menu)
        cols_btn.setToolTip(tr("Show or hide columns"))
        rh.addWidget(cols_btn)
        rl.addWidget(rhead)
        self.regs = self._flat_table([tr("Register")] + [tr(c) for c in REG_COLUMNS])
        self.regs.setRowCount(16)
        self.regs.setFont(look.mono_font())
        self.regs.verticalHeader().setDefaultSectionSize(26)
        hh = self.regs.horizontalHeader()
        hh.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        hh.customContextMenuRequested.connect(lambda p: self.col_menu.exec(hh.mapToGlobal(p)))
        hh.setStretchLastSection(True)
        for i in range(16):
            name = f"R{i}" + ("  " + tr("(zero)") if i == 0 else "  " + tr("(temp)") if i >= 14 else "")
            self.regs.setItem(i, 0, QTableWidgetItem(name))
            for c in range(1, 1 + len(REG_COLUMNS)):
                self.regs.setItem(i, c, QTableWidgetItem("—" if c == 1 else ""))
        self.regs.setColumnWidth(0, 120)
        self.regs.setColumnWidth(1, 130)
        self.regs.setColumnWidth(2, 120)
        self.regs.setColumnWidth(3, 120)
        self._apply_columns()
        rl.addWidget(self.regs, 1)
        right = QSplitter(Qt.Orientation.Vertical)
        right.setObjectName("Flat")
        right.setHandleWidth(1)
        right.addWidget(rc)
        right.addWidget(self._build_history())
        right.setSizes([520, 260])
        split.addWidget(right)
        split.setSizes([340, 1000])
        split.setStretchFactor(1, 1)
        split.setCollapsible(0, False)
        lay.addWidget(split)
        return page

    # ---------------------------------------------------------------- history
    def _build_history(self):
        """Core state changes, loads, resets and errors, newest first."""
        card = QFrame()
        card.setObjectName("Panel")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(0)
        head = QFrame()
        head.setObjectName("PanelHead")
        hl = QHBoxLayout(head)
        hl.setContentsMargins(14, 5, 8, 5)
        hl.addWidget(look.label(tr("History").upper(), "section"))
        self.hist_errs = look.Pill("")
        hl.addWidget(self.hist_errs)
        hl.addStretch(1)
        self.hist_only_err = QPushButton(tr("Errors only"))
        self.hist_only_err.setCheckable(True)
        self.hist_only_err.toggled.connect(lambda _on: self._fill_history())
        hl.addWidget(self.hist_only_err)
        hl.addWidget(look.button(tr("Clear"), None, self.clear_history, tr("Clear the history")))
        cl.addWidget(head)
        t = self._flat_table([tr("Time"), tr("Event"), "PC", tr("Detail")])
        t.setFont(self.font())
        t.horizontalHeader().setStretchLastSection(True)
        t.setColumnWidth(0, 100)
        t.setColumnWidth(1, 120)
        t.setColumnWidth(2, 60)
        self.hist_table = t
        cl.addWidget(t, 1)
        self._fill_history()
        return card

    def log_event(self, event, pc=None, detail="", kind=""):
        """One row of the history; kind: err, warn, ok or ""."""
        now = time.time()
        stamp = time.strftime("%H:%M:%S", time.localtime(now)) + f".{int(now * 1000) % 1000:03d}"
        self.history.insert(0, (stamp, event, "" if pc is None else str(pc), detail, kind))
        del self.history[HISTORY_MAX:]
        self._fill_history()

    def clear_history(self):
        self.history = []
        self._fill_history()

    def _fill_history(self):
        if not hasattr(self, "hist_table"):
            return
        rows = [h for h in self.history if h[4] == "err" or not self.hist_only_err.isChecked()]
        colors = {"err": look.color("danger"), "warn": look.color("warning"), "ok": look.color("success")}
        t = self.hist_table
        t.setRowCount(len(rows))
        for i, (stamp, event, pc, detail, kind) in enumerate(rows):
            for c, text in enumerate((stamp, event, pc, detail)):
                it = QTableWidgetItem(text)
                if c in (0, 2):
                    it.setFont(look.mono_font(-1))
                if c == 1 and kind in colors:
                    it.setForeground(colors[kind])
                    f = it.font()
                    f.setBold(True)
                    it.setFont(f)
                t.setItem(i, c, it)
        n = sum(1 for h in self.history if h[4] == "err")
        self.hist_errs.set(tr("{0} errors").format(n) if n else "", "err")

    def _columns_changed(self):
        self.reg_cols = [a.data() for a in self.col_menu.actions() if a.isChecked()]
        self._apply_columns()
        self._remember(reg_columns=list(self.reg_cols))

    def _apply_columns(self):
        for i, c in enumerate(REG_COLUMNS):
            self.regs.setColumnHidden(i + 1, c not in self.reg_cols)

    def _write(self, writes, ok=None):
        self._call(lambda: self.client.batch([("write", o, v) for o, v in writes]), lambda _: ok and ok(),
                   tr("Write error"))

    def _bits_changed(self):
        self.ctrl_bits = sum(bit for bit, cb in self.bit_boxes.items() if cb.isChecked())
        self._write([(S.CTRL, self.ctrl_bits)])

    def pulse(self, bit):
        if bit == S.RESET:
            self.log_event(tr("Reset"), None, tr("Core to IDLE, R0–R15 cleared"))
        ops = [(S.CTRL, self.ctrl_bits | bit)]
        if bit == S.RUN and self.last and self.last["status"].state in ("IDLE", "DONE", "ERROR"):
            ops.insert(0, (S.ENTRY, self.entry_spin.value()))
        if bit == S.RESET and self.dmem_opts.get("on_reset"):
            v = int(self.dmem_opts.get("value", 0))
            ops += [(o, x) for batch in self.dmem_clear_batches(0, 1 << self.dmem_aw, v) for _w, o, x in batch]
        self._write(ops, self.refresh)
        if bit == S.RUN:
            self.auto.setChecked(True)

    def run_to_line(self):
        """Software breakpoint: STEP until the PC is the instruction of the cursor line."""
        if self.prog is None and not self.assemble():
            self.say(tr("Assemble the program first"))
            return
        no = self.editor.textCursor().blockNumber() + 1
        target = next((pc for pc, line in sorted(self.pc_line.items()) if line == no), None)
        if target is None:
            self.say(tr("No instruction on line {0}").format(no))
            return
        self._busy_op = True
        self._update_controls()
        bits = self.ctrl_bits

        def job():
            st = S.Status(self.client.read(S.STATUS, quiet=True))
            if st.state == "RUNNING":
                self.client.write(S.CTRL, bits | S.STOP)
            for n in range(RUN_TO_MAX_STEPS):
                st = S.Status(self.client.read(S.STATUS, quiet=True))
                if st.state in ("DONE", "ERROR") or (st.state == "PAUSED" and st.pc == target):
                    return st, n
                self.client.write(S.CTRL, bits | S.STEP, quiet=True)
            return st, RUN_TO_MAX_STEPS

        def ok(r):
            st, n = r
            self._busy_op = False
            self._update_controls()
            if st.pc == target and st.state == "PAUSED":
                self.say(tr("Stopped at line {0} (PC {1}) after {2} steps").format(no, target, n))
            else:
                self.say(tr("Line {0} not reached: {1} after {2} steps").format(no, st.state, n))
            self.refresh()
        self._call(job, ok, tr("Run to cursor"))

    # ---------------------------------------------------------------- refresh
    def read_caps(self):
        def ok(v):
            ident, cap = v
            if ident >> 16 != S.ID_SIGNATURE >> 16:
                self.say(tr("ID 0x{0:08X}: this is not a cmd_seq block").format(ident))
                return
            self.imem_aw, self.dmem_aw, _, sid = S.caps(cap)
            self.entry_spin.setMaximum((1 << self.imem_aw) - 1)
            self.blocks.set_sizes(self.imem_aw, self.dmem_aw)
            self._caps_text = tr("Code memory {0} · data memory {1} words · v{2}.{3}").format(
                1 << self.imem_aw, 1 << self.dmem_aw, (ident >> 8) & 0xFF, ident & 0xFF)
            self._update_title()
            self.dmem.setRowCount(min(1 << self.dmem_aw, MAX_DMEM_ROWS))
            self.dmem_title.setText(tr("{0} words · 0x{1:08X}").format(
                1 << self.dmem_aw, (self.base + S.DMEM_BASE) & 0xFFFFFFFF))
            for i in range(self.dmem.rowCount()):
                self.dmem.setItem(i, 0, self._ro(str(i)))
                self.dmem.setItem(i, 1, self._ro(f"0x{(self.base + S.DMEM_BASE + 4 * i) & 0xFFFFFFFF:08X}"))
            self._dmem_prev = {}
            self.refresh()
        self._call(lambda: self.client.batch([("read", S.ID), ("read", S.CAPS)], quiet=True), ok)

    def _tick(self):
        """Read the feeds that are due (one request); nothing while another request runs."""
        if not self.auto.isChecked() or not self.connected or self.bus.pending or self._busy_op:
            return
        now = time.monotonic()
        on_dmem = self.tabs.currentWidget() is self.dmem_page
        due = [f for f in self.feeds.values() if f.interval and f.enabled and not f.paused and now >= f.due
               and (f.key != "dmem" or on_dmem)]
        if due:
            self.refresh(quiet=True, feeds=due)

    def refresh(self, quiet=False, feeds=None):
        """Read the card: the given feeds, or (a refresh asked for) the status, the I-mem check
        and, on the D-mem tab, D-mem."""
        if not self.connected:
            return
        if feeds is None:
            keys = {"status", "imem"} | ({"dmem"} if self.tabs.currentWidget() is self.dmem_page else set())
        else:
            keys = {f.key for f in feeds}
        ops = []
        if "status" in keys:
            ops += [("read", o) for o in STATUS_OPS]
        if "imem" in keys:
            ops += [("read", o) for o in IMEM_OPS]
        if "dmem" in keys:
            ops += [("read", S.DMEM_BASE + 4 * i) for i in range(self.dmem.rowCount())]
        if not ops:
            return
        now = time.monotonic()
        for k in keys:                            # next read of a feed: counted from this one
            f = self.feeds[k]
            f.due = now + f.interval / 1000
        t0 = time.perf_counter()
        self._call(lambda: self.client.batch(ops, quiet=True), lambda v: self._show(v, keys, t0),
                   tr("Read"), fail=lambda exc: self._read_failed(keys, exc, feeds is None))

    def _read_failed(self, keys, exc, asked):
        """A failed read: counted; by the policy the feeds are retried more slowly, paused, or
        (as before) everything stops with a dialog."""
        self.read_errors += 1
        self._update_read_lbl()
        if self.policy == "dialog":
            self.auto.setChecked(False)
            QMessageBox.critical(self, tr("Read error"), str(exc))
            return
        now = time.monotonic()
        if not any(self.feeds[k].failures for k in keys):           # the first of a series
            self.log_event(tr("Read failed"), None, str(exc), "warn")
        for k in keys:
            f = self.feeds[k]
            f.failures += 1
            if self.policy == "pause" and not asked:
                f.paused = True
            else:
                f.due = now + f.retry_ms() / 1000
        self._last_exc = str(exc)
        self._update_banner()
        self._update_live_btn()

    def _update_banner(self):
        failing = [f for f in self.feeds.values() if (f.failures or f.paused) and f.enabled]
        if not failing:
            if self.banner.property("state") != "err":
                self.banner.hide()
            return
        if self._dismissed:
            return
        n = max(f.failures for f in failing)
        when = tr("values shown are from {0}").format(self.last_ok[0]) if self.last_ok else tr("nothing read yet")
        exc = getattr(self, "_last_exc", "")
        paused = [f for f in failing if f.paused]
        if paused:
            text = tr("{0} ({1} in a row). Paused: {2}; {3}.").format(
                exc, n, ", ".join(tr(f.name) for f in paused), when)
        else:
            text = tr("{0} ({1} in a row). Retrying every {2}; {3}.").format(
                exc, n, interval_text(max(f.retry_ms() for f in failing)), when)
        self.banner.show_text(text, "", retry=True, resume=bool(paused))

    def retry_now(self):
        for f in self.feeds.values():
            f.due = 0.0
            f.paused = False
        self._dismissed = False
        self.refresh()

    def resume_feeds(self):
        for f in self.feeds.values():
            f.paused = False
            f.failures = 0
            f.due = 0.0
        self._dismissed = False
        self.banner.hide()
        self._update_live_btn()

    def dismiss_banner(self):
        self._dismissed = self.banner.property("state") != "err"
        self.banner.setProperty("state", "")
        self.banner.hide()

    def _update_read_lbl(self):
        parts = []
        if self.last_ok:
            parts.append(tr("Last read {0} · {1} ms").format(*self.last_ok))
        if self.read_errors:
            parts.append(tr("{0} read errors").format(self.read_errors))
        self.read_lbl.setText("  ·  ".join(parts))

    def _show(self, v, keys, t0):
        ms = round((time.perf_counter() - t0) * 1000)
        self.last_ok = (time.strftime("%H:%M:%S"), ms)
        recovered = any(self.feeds[k].failures for k in keys)
        for k in keys:
            self.feeds[k].failures = 0
            self.feeds[k].paused = False
        if not any(f.failures or f.paused for f in self.feeds.values()):
            self._dismissed = False
            if recovered:
                self.banner.hide()
        else:
            self._update_banner()
        self._update_read_lbl()
        self._update_live_btn()
        i = 0
        if "status" in keys:
            self._show_status(v[i:i + len(STATUS_OPS)])
            i += len(STATUS_OPS)
        if "imem" in keys:
            self.card = tuple(v[i:i + 2])
            i += 2
            self._update_card_pill()
        if "dmem" in keys:
            self._show_dmem(v[i:])

    def _show_status(self, v):
        st = S.Status(v[0])
        err_code, err_pc, err_addr, irq, snap, tim, ctrl = v[1:8]
        regs = v[8:24]
        self.last = {"status": st, "regs": regs}
        if st.state != self._last_state:
            if self._last_state is not None or st.state == "ERROR":
                if st.state == "ERROR":
                    self.log_event(tr("Error"), err_pc, f"{S.err_text(err_code)} · ERR_ADDR 0x{err_addr:08X}", "err")
                else:
                    self.log_event(tr(st.state.capitalize()), st.pc if st.state in ("RUNNING", "PAUSED") else None,
                                   "", "ok" if st.state == "DONE" else "")
            self._last_state = st.state
        self._update_run_btn()
        state_kind = {"RUNNING": "accent", "PAUSED": "warn", "DONE": "ok", "ERROR": "err"}.get(st.state, "")
        state = tr(st.state.capitalize())
        self.state_pill.set(state + (f" · PC {st.pc}" if st.state in ("RUNNING", "PAUSED", "ERROR") else ""), state_kind)
        self.core_badge.set(state.upper(), state_kind or "neutral")
        no = self.pc_line.get(st.pc) if self.prog is not None else None
        src = ""
        if no:
            block = self.editor.document().findBlockByNumber(no - 1)
            src = f"{no}: {block.text().strip()}"
        vals = {"state": state, "pc": str(st.pc), "line": src or "—",
                "flags": st.flags_text(),
                "err": (S.err_text(err_code) if st.err else "—"), "err_pc": str(err_pc),
                "err_addr": f"0x{err_addr:08X}",
                "irq": " ".join(n for b, n in ((1, "DONE"), (2, "ERR"), (4, "IRQ")) if irq & b) or "—",
                "snap": str(snap), "timer": str(tim),
                "drain": tr("abandoned transfer in flight") if (st.wr_drain or st.rd_drain) else tr("idle")}
        for k, text in vals.items():
            self.st_vals[k].setText(text)
        for i, r in enumerate(regs):
            for c, text in enumerate((f"0x{r:08X}", str(r), str(signed(r)), binary(r)), 1):
                self.regs.item(i, c).setText(text)
        bits = ctrl & S.SETTING_BITS
        if bits != self.ctrl_bits:
            self.ctrl_bits = bits
            for bit, cb in self.bit_boxes.items():
                cb.blockSignals(True)
                cb.setChecked(bool(bits & bit))
                cb.blockSignals(False)
                cb.update()
        self._highlight()
        if self.feeds["blocks"].enabled:
            self._highlight_block(st, err_pc)

    def _highlight_block(self, st, err_pc):
        """The block of the instruction at the PC (when the program came from the block editor)."""
        bid, tag = None, ""
        text = self.editor.toPlainText()
        gen = next((g for g in (self._gen, self.blocks.prog) if g is not None and g.text == text), None)
        if gen is not None and self.prog is not None and st.state in ("RUNNING", "PAUSED", "ERROR"):
            pc = err_pc if st.state == "ERROR" else st.pc
            bid = gen.block_of_line(self.pc_line.get(pc, 0))
            tag = ("ERR_PC " if st.state == "ERROR" else "PC ") + str(pc)
        self.blocks.canvas.set_active(bid, tag, follow=self.follow.isChecked())

    # ================================================================ block editor
    def to_blocks(self):
        """The program editor's program -> the block editor (asm2blocks)."""
        text = self.editor.toPlainText()
        if not text.strip():
            self.say(tr("The Code view is empty"))
            return
        base_dir = os.path.dirname(self.path) if self.path else os.getcwd()
        stem = os.path.splitext(self.path)[0] if self.path else ""
        if self.blocks.convert_text(text, base_dir, stem + ".seqblocks.json" if stem else ""):
            self.tabs.setCurrentWidget(self.blocks)

    def from_blocks(self, run=False):
        """The block editor's program into the program editor; assemble it (and load and run)."""
        gen = self.blocks.prog
        if gen is None or gen.errors or not self.blocks.asm_ok:
            self.say(tr("The block program has problems: see the list under the generated program"))
            return
        text = gen.text
        cur = self.editor.toPlainText()
        hand_made = self._gen is None or cur != self._gen.text
        if self.editor.document().isModified() and cur != text and hand_made:
            if not look.confirm(self, tr(TITLE), tr("Replace the text of the Code view with the code made from the blocks?"),
                                tr("Replace")):
                return
        self.path = self.blocks.program_path()
        self.editor.setPlainText(text)
        self._gen = gen
        if self.path:
            self.save_program()
        else:
            self.editor.document().setModified(False)
            self._file_text()
            self._remember()
        if not self.assemble():
            self.tabs.setCurrentWidget(self.program_page)
            return
        if run:
            self.load(run=True)
        else:
            self.say(tr("Program made from the blocks: {0} instructions").format(len(self.prog)))

    # ================================================================ D-mem tab
    def _build_dmem_tab(self):
        page = QWidget()
        page.setObjectName("Page")
        lay = QVBoxLayout(page)
        lay.setContentsMargins(12, 10, 12, 8)
        lay.setSpacing(8)
        b = look.button(tr("Read"), None, self.refresh)
        self._io.append(b)
        self.dmem_live = look.Switch(tr("Live"))
        self.dmem_live.setChecked(self.feeds["dmem"].enabled)
        self.dmem_live.setToolTip(tr("Read the data memory periodically while this view is open (Live updates must be on)"))
        self.dmem_live.toggled.connect(lambda on: self.set_feed("dmem", enabled=on))
        self.dmem_find = QLineEdit()
        self.dmem_find.setPlaceholderText(tr("Word or value"))
        self.dmem_find.setClearButtonEnabled(True)
        self.dmem_find.setMaximumWidth(220)
        self.dmem_find.textChanged.connect(lambda _t: self._filter_dmem())
        self.dmem_nz = QCheckBox(tr("Non-zero only"))
        self.dmem_nz.toggled.connect(lambda _on: self._filter_dmem())
        b_csv = look.button(tr("Export CSV…"), None, self.export_dmem)
        b_clear = look.button(tr("Clear…"), "dangerText", self.clear_dmem_dialog, tr("Write a value into data memory words"))
        self._io.append(b_clear)
        self.dmem_title = look.label("", "muted")
        self.dmem_title.setFont(look.mono_font(-1))
        lay.addLayout(look.hline(look.label(tr("Data memory"), "cardTitle"), self.dmem_title, 16, b, self.dmem_live, 12,
                                 self.dmem_find, self.dmem_nz, "stretch", b_csv, b_clear, stretch=False))
        self.dmem = QTableWidget(0, 4)
        self.dmem.setHorizontalHeaderLabels([tr("Word"), tr("Address"), tr("Hex"), tr("Decimal")])
        self.dmem.verticalHeader().hide()
        self.dmem.setFont(look.mono_font())
        self.dmem.setShowGrid(False)
        self.dmem.verticalHeader().setDefaultSectionSize(26)
        self.dmem.setAlternatingRowColors(True)
        self.dmem.horizontalHeader().setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.dmem.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.dmem.setColumnWidth(0, 70)
        self.dmem.setColumnWidth(1, 130)
        self.dmem.setColumnWidth(2, 130)
        self.dmem.itemChanged.connect(self._dmem_edited)
        lay.addWidget(self.dmem, 1)
        self.dmem_lbl = look.label("", "muted")
        self.dmem_lbl.setToolTip(tr("With SNAP_EN the published bank is shown."))
        lay.addWidget(self.dmem_lbl)
        return page

    @staticmethod
    def _ro(text):
        it = QTableWidgetItem(text)
        it.setFlags(it.flags() & ~Qt.ItemFlag.ItemIsEditable)
        return it

    def _set_dmem(self, i, v):
        self.dmem.blockSignals(True)
        changed = i in self._dmem_prev and self._dmem_prev[i] != v
        self._dmem_prev[i] = v
        hx = QTableWidgetItem(f"0x{v:08X}")
        dec = self._ro(str(v))
        if changed:
            for it in (hx, dec):
                it.setBackground(look.color("accent_soft"))
                it.setForeground(look.color("accent"))
        self.dmem.setItem(i, 2, hx)
        self.dmem.setItem(i, 3, dec)
        self.dmem.blockSignals(False)

    def _show_dmem(self, vals):
        for i, d in enumerate(vals):
            self._set_dmem(i, d)
        self._filter_dmem()

    def _filter_dmem(self):
        q = self.dmem_find.text().strip().lower()
        nz_only = self.dmem_nz.isChecked()
        nz = 0
        for i in range(self.dmem.rowCount()):
            v = self._dmem_prev.get(i)
            nz += bool(v)
            hide = (nz_only and not v) or (bool(q) and not (
                q == str(i) or (v is not None and (q in f"0x{v:08x}" or q == str(v)))))
            self.dmem.setRowHidden(i, hide)
        if self._dmem_prev:
            self.dmem_lbl.setText(tr("{0} of {1} words non-zero · double-click a value to write it").format(
                nz, self.dmem.rowCount()))
        else:
            self.dmem_lbl.setText(tr("Double-click a value to write it"))

    def _dmem_edited(self, item):
        if item.column() != 2:
            return
        try:
            v = int(item.text(), 0) & 0xFFFFFFFF
        except ValueError:
            self.say(tr("Not a number: {0}").format(item.text()))
            return
        i = item.row()
        self._write([(S.DMEM_BASE + 4 * i, v)], lambda: self._set_dmem(i, v))

    @staticmethod
    def dmem_clear_batches(first, count, value=0):
        """Requests that write `value` into D[first .. first+count-1] through DMEM_PTR / DMEM_DATA."""
        out = [[("write", S.DMEM_PTR, first)]]
        for i in range(0, count, DMEM_CLEAR_CHUNK):
            out.append([("write", S.DMEM_DATA, value)] * min(DMEM_CLEAR_CHUNK, count - i))
        return out

    def clear_dmem_dialog(self):
        size = min(1 << self.dmem_aw, MAX_DMEM_ROWS)
        dlg = ClearDialog(self, size, self.dmem_opts, bool(self.ctrl_bits & S.SNAP_EN))
        if not dlg.exec():
            return
        value = dlg.result_value()
        self.dmem_opts = {"on_load": dlg.on_load.isChecked(), "on_reset": dlg.on_reset.isChecked(), "value": value}
        self._remember(dmem_clear=dict(self.dmem_opts))
        self.clear_dmem(*dlg.span(), value)

    def clear_dmem(self, first, count, value=0):
        batches = self.dmem_clear_batches(first, count, value)

        def job():
            for b in batches:
                self.client.batch(b, quiet=True)

        def ok(_r):
            self.say(tr("Data memory cleared: {0} words from D[{1}]").format(count, first))
            self._dmem_prev = {}
            self.refresh()
        self._call(job, ok, tr("Clear data memory"))

    def export_dmem(self):
        path, _ = QFileDialog.getSaveFileName(self, tr("Export data memory"), f"{self.ip_name.lower()}_dmem.csv",
                                              tr("CSV file (*.csv)"))
        if not path:
            return
        try:
            with open(path, "w", newline="", encoding="utf-8") as fh:
                w = csv.writer(fh)
                w.writerow(["index", "address", "hex", "decimal"])
                for i in range(self.dmem.rowCount()):
                    v = self._dmem_prev.get(i)
                    w.writerow([i, self.dmem.item(i, 1).text() if self.dmem.item(i, 1) else "",
                                f"0x{v:08X}" if v is not None else "", v if v is not None else ""])
        except OSError as exc:
            self.action_failed(tr("Export data memory"), exc)
            return
        self.say(tr("Saved {0}").format(path))


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("cmd_seq interface")
    try:
        client = AxilClient.from_env("cmd_seq interface")
    except (AxilError, OSError) as exc:
        look.use_language(os.environ.get("AXIL_STUDIO_LANG", "en"))
        QMessageBox.critical(None, tr(TITLE), tr("This window is opened from AXIL Studio's UART-to-AXI Debug "
                                                 "Bridge (IP interface of cmd_seq).") + f"\n\n{exc}")
        return 2
    look.use_language(client.lang)
    look.apply(app, client.theme)
    w = SeqWindow(client)
    w.show()
    code = app.exec()
    w.bus.shutdown()
    client.close()
    return code


if __name__ == "__main__":
    sys.exit(main())
