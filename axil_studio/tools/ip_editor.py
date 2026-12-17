"""IP editor steps of the Register Map Editor (owner-approved screens, 2026-12-17, D13 / D14).

An IP is a core (VHDL entity) plus a register map; AXIL Studio generates per instance the register block
and the AXI wrapper that joins it to the core with wires only (axil_studio/core/ipwrap.py). Everything is
set here, with no Python, and kept in the register map template file:

    Core -> Parameters -> Registers -> Connections -> Check and save

A step list on the left (each with an ok / warning mark, any step can be opened), the step on the right.
A plain register map (no IP keys) shows only the Registers step: the editor as it always was.
Connections are edited in a table; a live diagram of the wrapper only shows them (clicking a wire selects
its row).
"""

import math
import os

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QFileDialog, QFormLayout, QHBoxLayout,
                               QHeaderView, QLineEdit, QListWidget, QListWidgetItem, QPlainTextEdit, QSplitter,
                               QStackedWidget, QStyledItemDelegate, QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget)

from axil_studio import theme, ui
from axil_studio.core import ipwrap as W
from axil_studio.core import regtemplate as T
from axil_studio.core import vhdlparse as VP
from axil_studio.core.axilgen import SpecError
from axil_studio.i18n import language, tr

STEP_CORE, STEP_PARAMS, STEP_REGS, STEP_CONNECT, STEP_CHECK = range(5)
STEP_NAMES = (tr("Core"), tr("Parameters"), tr("Registers"), tr("Connections"), tr("Check and save"))
CLOCK_NAMES = ("clk", "i_clk", "aclk", "clock", "s_axi_aclk")
RESET_NAMES = ("rst_n", "i_reset_n", "aresetn", "rstn", "reset_n", "i_rst_n", "s_axi_aresetn")


def is_ip_definition(d):
    """The register spec dict is an IP definition or a template (has parameters or IP keys)."""
    return T.is_template(d) or any(k in d for k in W.IP_KEYS)


def _cell(text, editable=True):
    it = QTableWidgetItem("" if text is None else str(text))
    if not editable:
        it.setFlags(it.flags() & ~Qt.ItemFlag.ItemIsEditable)
    return it


def _table(headers, stretch=None):
    t = QTableWidget(0, len(headers))
    t.setHorizontalHeaderLabels(headers)
    t.verticalHeader().setVisible(False)
    t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    t.setAlternatingRowColors(True)
    h = t.horizontalHeader()
    for c in range(len(headers)):
        h.setSectionResizeMode(c, QHeaderView.ResizeMode.Stretch if c == stretch
                               else QHeaderView.ResizeMode.ResizeToContents)
    return t


def _strip_slice(text):
    return str(text).split("[", 1)[0].strip()


# ============================================================================ model helpers
def suggestions(d, inst):
    """[(kind, connection or pin dict, text)]: what to do with core ports that nothing connects.
    kind: "connect" (an existing register block port or the bus matches by name) or "pin"."""
    if inst is None or inst.core is None:
        return []
    connected = set()
    for c in d.get("connect", []) or []:
        connected.add(_strip_slice(c.get("from", "")).lower())
        for t in ([c.get("to")] if isinstance(c.get("to"), str) else c.get("to", [])):
            connected.add(_strip_slice(t).lower())
    regs = {k: v for k, v in inst.ends.items() if k.startswith("regs.")}
    pins = {p.get("name", "").lower() for p in d.get("pins", []) or []}
    cond = (d.get("core") or {}).get("if")
    out = []
    for p in inst.core.ports:
        key = f"core.{p.name}"
        if key.lower() in connected or key not in inst.ends:
            continue
        dr, w, _ = inst.ends[key]
        low = p.name.lower()
        extra = {"if": cond} if cond else {}
        if dr == "dst" and low in CLOCK_NAMES:
            out.append(("connect", dict({"from": "bus.aclk", "to": key}, **extra), f"bus.aclk -> {key}"))
            continue
        if dr == "dst" and low in RESET_NAMES:
            out.append(("connect", dict({"from": "bus.aresetn", "to": key}, **extra), f"bus.aresetn -> {key}"))
            continue
        base = low[2:] if low[:2] in ("i_", "o_") else low
        want = "src" if dr == "dst" else "dst"
        match = [k for k, (rd, rw, _) in regs.items() if rd == want and rw == w
                 and (k[5:].lower()[2:] == base or k[5:].lower()[2:].startswith(base + "_"))]
        if dr == "dst" and len(match) == 1:
            out.append(("connect", dict({"from": match[0], "to": key}, **extra), f"{match[0]} -> {key}"))
        elif dr == "src" and match:
            out.append(("connect", dict({"from": key, "to": match if len(match) > 1 else match[0]}, **extra),
                        f"{key} -> {', '.join(match)}"))
        elif low not in pins:
            pin = dict({"name": p.name, "dir": "in" if dr == "dst" else "out", "width": w, "scalar": w == 1,
                        "desc": ""}, **extra)
            conn = dict({"from": f"pin.{p.name}", "to": key} if dr == "dst" else {"from": key, "to": f"pin.{p.name}"},
                        **extra)
            out.append(("pin", (pin, conn), tr("make pin {0}").format(p.name)))
    return out


def apply_suggestions(d, inst):
    """Add every suggestion to definition `d`; returns how many."""
    n = 0
    for kind, item, _ in suggestions(d, inst):
        if kind == "connect":
            d.setdefault("connect", []).append(item)
        else:
            pin, conn = item
            d.setdefault("pins", []).append(pin)
            d.setdefault("connect", []).append(conn)
        n += 1
    return n


def step_problems(inst):
    """{step: [messages]} of a built instance (errors and warnings sorted to the step they belong to)."""
    out = {s: [] for s in range(5)}
    for msg in (inst.errors if inst else []):
        low = msg.lower()
        if "connect[" in low or "pins[" in low or "not driven" in low or "pin name" in low:
            s = STEP_CONNECT
        elif "core" in low or "entity" in low or "generic" in low:
            s = STEP_CORE
        elif "parameter" in low or "derived" in low or "checks[" in low or "outside" in low:
            s = STEP_PARAMS
        elif low.startswith("registers[") or "register" in low:
            s = STEP_REGS
        else:
            s = STEP_PARAMS
        out[s].append(msg)
    return out


# ============================================================================ wrapper diagram
class WireDiagram(QWidget):
    """Read-only drawing of the AXI wrapper: AXI on the left, register block, core, pins on the right,
    one line per connection. A click on a line emits its connection index."""

    wireClicked = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(220)
        self.inst, self.d, self._wires, self._sel = None, {}, [], -1

    def sizeHint(self):
        return QSize(640, 260)

    def set_data(self, d, inst):
        self.d, self.inst = d, inst
        self.update()

    def select(self, k):
        self._sel = k
        self.update()

    def _edges(self):
        """[(connection index, source key, destination key)] of the connections drawn."""
        out = []
        for k, c in enumerate(self.d.get("connect", []) or []):
            tos = [c.get("to")] if isinstance(c.get("to"), str) else (c.get("to") or [])
            for to in tos:
                out.append((k, _strip_slice(c.get("from", "")), _strip_slice(to)))
        return out

    def _layout(self):
        """({endpoint key: QPointF}, register box, core box, {wire: lane x}).

        Readable without wires over the boxes: register ports that go straight to pins come first and pass
        above the core; a core port faces the side it connects to (register block / bus on the left, pins on
        the right); each wire between the boxes has its own vertical lane; a pin sits at the height of the
        port it connects to."""
        w, h = self.width(), self.height()
        inst = self.inst
        edges = self._edges()
        peer = {}
        for _, a, b in edges:
            peer.setdefault(a, set()).add(b.split(".")[0])
            peer.setdefault(b, set()).add(a.split(".")[0])
        regs = [k for k in (inst.ends if inst else {}) if k.startswith("regs.")]
        regs.sort(key=lambda k: 0 if "pin" in peer.get(k, ()) else 1)
        n_top = sum(1 for k in regs if "pin" in peer.get(k, ()))
        core = [f"core.{p.name}" for p in inst.core.ports] if inst is not None and inst.core is not None else []
        left = [k for k in core if peer.get(k, set()) & {"regs", "bus"}]
        right = [k for k in core if k not in left]
        top, bot = 34, h - 40
        step = (bot - top - 22) / (len(regs) + 1) if regs else 20
        rbox = QRectF(w * 0.13, top, w * 0.25, bot - top)
        pos = {}
        for k, key in enumerate(regs):
            pos[key] = QPointF(rbox.right(), top + 22 + (k + 1) * step)
        cbox = None
        if core:
            ctop = top + 22 + (n_top + 0.5) * step if n_top else top + 10
            cbox = QRectF(w * 0.55, ctop, w * 0.2, bot - ctop)
            for keys, x in ((left, cbox.left()), (right, cbox.right())):
                for k, key in enumerate(keys):
                    pos[key] = QPointF(x, cbox.top() + 22 + (k + 1) * (cbox.height() - 22) / (len(keys) + 1))
        pos["bus.aclk"] = QPointF(rbox.left() - 24, bot + 12)
        pos["bus.aresetn"] = QPointF(rbox.left() - 24, bot + 26)
        used = []
        for pd in self.d.get("pins", []) or []:
            key = f"pin.{pd.get('name')}"
            ys = [pos[o].y() for _, a, b in edges for o in ((b,) if a == key else (a,) if b == key else ())
                  if o in pos]
            y = ys[0] if ys else top + 22
            while any(abs(y - u) < 14 for u in used):
                y += 14
            used.append(y)
            pos[key] = QPointF(w - 70, y)
        gap_l, gap_r = rbox.right() + 10, (cbox.left() if cbox else w - 80) - 10
        inner = [e for e in edges if (e[1].split(".")[0] in ("regs", "bus") and e[2].startswith("core."))
                 or (e[1].startswith("core.") and e[2].startswith("regs."))]
        lanes = {e: gap_l + (n + 1) * (gap_r - gap_l) / (len(inner) + 1) for n, e in enumerate(inner)}
        return pos, rbox, cbox, lanes

    def paintEvent(self, _ev):
        t = theme.manager().tokens
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), QColor(t["diagram_bg"]))
        if self.inst is None or self.inst.spec is None:
            p.setPen(QColor(t["muted"]))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, tr("The diagram appears once the IP builds."))
            return
        pos, rbox, cbox, lanes = self._layout()
        small = theme.mono_font(-1)
        p.setFont(small)
        p.setPen(QPen(QColor(t["border"]), 1, Qt.PenStyle.DashLine))
        p.drawRoundedRect(QRectF(4, 4, self.width() - 8, self.height() - 8), 6, 6)
        p.setPen(QColor(t["muted"]))
        p.drawText(QPointF(12, 20), tr("{0} (AXI wrapper)").format(self.inst.name))
        for box, kind, title in ((rbox, "master", f"{self.inst.name}_regs"),
                                 (cbox, "bridge", self.inst.core.name if self.inst.core is not None else "")):
            if box is None:
                continue
            fill, border, tcol = theme.block_colors(kind, t)
            p.setPen(QPen(QColor(border), 1.2))
            p.setBrush(QColor(fill))
            p.drawRoundedRect(box, 5, 5)
            p.setPen(QColor(tcol))
            p.drawText(QRectF(box.left(), box.top() + 4, box.width(), 16), Qt.AlignmentFlag.AlignHCenter, title)
        p.setPen(QPen(QColor(t["text"]), 2))
        p.drawLine(QPointF(rbox.left() - 34, rbox.center().y()), QPointF(rbox.left(), rbox.center().y()))
        p.setPen(QColor(t["text"]))
        p.drawText(QPointF(8, rbox.center().y() - 6), "AXI4-Lite")
        # port labels
        p.setPen(QColor(t["muted"]))
        for key, pt in pos.items():
            name = key.split(".", 1)[1]
            if key.startswith("regs."):
                p.drawText(QRectF(rbox.left() + 4, pt.y() - 7, rbox.width() - 8, 14),
                           Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, name)
            elif key.startswith("pin."):
                p.drawText(QPointF(pt.x() + 6, pt.y() + 4), name)
            elif key.startswith("core.") and cbox is not None:
                align = Qt.AlignmentFlag.AlignLeft if pt.x() <= cbox.left() + 1 else Qt.AlignmentFlag.AlignRight
                p.drawText(QRectF(cbox.left() + 4, pt.y() - 7, cbox.width() - 8, 14),
                           align | Qt.AlignmentFlag.AlignVCenter, name)
        # wires
        self._wires = []
        for e in self._edges():
            k, sa, sb = e
            a, b = pos.get(sa), pos.get(sb)
            if a is None or b is None:
                continue
            x = lanes[e] if e in lanes else max(a.x(), b.x()) - 30
            pts = [a, QPointF(x, a.y()), QPointF(x, b.y()), b]
            self._wires.append((k, pts))
            col = t["accent"] if k == self._sel else t["faint"] if sa.startswith("bus.") \
                else t["acc_RO"] if sa.startswith("core.") else t["acc_RW"]
            p.setPen(QPen(QColor(col), 2.4 if k == self._sel else 1.3))
            for i in range(3):
                p.drawLine(pts[i], pts[i + 1])
        p.setPen(QColor(t["muted"]))
        for key in ("bus.aclk", "bus.aresetn"):
            pt = pos[key]
            p.drawText(QRectF(4, pt.y() - 7, pt.x() - 8, 14),
                       Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, key.split(".")[1])
        p.end()

    def mousePressEvent(self, ev):
        pt = ev.position()
        best, best_d = -1, 6.0
        for k, pts in self._wires:
            for i in range(3):
                d = _seg_dist(pt, pts[i], pts[i + 1])
                if d < best_d:
                    best, best_d = k, d
        if best >= 0:
            self.select(best)
            self.wireClicked.emit(best)


def _seg_dist(p, a, b):
    dx, dy = b.x() - a.x(), b.y() - a.y()
    L = dx * dx + dy * dy
    u = 0 if L == 0 else max(0.0, min(1.0, ((p.x() - a.x()) * dx + (p.y() - a.y()) * dy) / L))
    return math.hypot(a.x() + u * dx - p.x(), a.y() + u * dy - p.y())


# ============================================================================ steps
class _Step(QWidget):
    changed = Signal()

    def __init__(self, editor):
        super().__init__()
        self.ed = editor
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(12, 12, 12, 12)
        self.lay.setSpacing(10)
        self._filling = False

    @property
    def d(self):
        return self.ed.template

    def refresh(self):
        pass


class CoreStep(_Step):
    def __init__(self, editor):
        super().__init__(editor)
        self.lay.addWidget(ui.note(tr("The core is the IP's own VHDL entity. Its generics and ports are read from the "
                                      "file; the register block and the AXI wrapper are generated around it.")))
        form = QFormLayout()
        self.entity_ed = QLineEdit()
        self.entity_ed.setPlaceholderText("my_core")
        self.if_ed = QLineEdit()
        self.if_ed.setPlaceholderText(tr("always"))
        self.if_ed.setToolTip(tr("Expression: the core is left out when it is false (e.g. NIN > 0)"))
        form.addRow(tr("Entity"), self.entity_ed)
        form.addRow(tr("Present when"), self.if_ed)
        self.lay.addLayout(form)
        srow = QHBoxLayout()
        self.src_list = QListWidget()
        self.src_list.setMaximumHeight(70)
        srow.addWidget(self.src_list, 1)
        col = QVBoxLayout()
        col.addWidget(ui.button(tr("Add file…"), "plus", "ghost", self.add_source, tr("Add a VHDL source of the core")))
        col.addWidget(ui.button(tr("Remove"), None, "ghost", self.remove_source))
        col.addStretch(1)
        srow.addLayout(col)
        self.lay.addWidget(ui.label(tr("Source files"), "section"))
        self.lay.addLayout(srow)
        self.status_lbl = ui.label("", "muted", wrap=True)
        self.lay.addWidget(self.status_lbl)
        split = QSplitter(Qt.Orientation.Horizontal)
        g = QWidget()
        gl = QVBoxLayout(g)
        gl.setContentsMargins(0, 0, 0, 0)
        gl.addWidget(ui.label(tr("Generics"), "section"))
        self.gen = _table([tr("Generic"), tr("Type"), tr("Range"), tr("Default"), tr("Value (expression)")], 4)
        gl.addWidget(self.gen)
        pw = QWidget()
        pl = QVBoxLayout(pw)
        pl.setContentsMargins(0, 0, 0, 0)
        pl.addWidget(ui.label(tr("Ports"), "section"))
        self.ports = _table([tr("Port"), tr("Direction"), tr("Type")], 2)
        pl.addWidget(self.ports)
        split.addWidget(g)
        split.addWidget(pw)
        self.lay.addWidget(split, 1)
        self.entity_ed.editingFinished.connect(self._form)
        self.if_ed.editingFinished.connect(self._form)
        self.gen.itemChanged.connect(self._gen_edited)

    def _core(self):
        return self.d.setdefault("core", {})

    def entity(self):
        """The parsed core entity (vhdlparse.Entity) or None, with a status text."""
        core = self.d.get("core") or {}
        name = core.get("entity", "")
        for s in core.get("sources", []):
            path = os.path.join(self.ed.base_dir, s)
            try:
                with open(path, encoding="utf-8") as fh:
                    ents = VP.parse_entities(fh.read())
            except (OSError, VP.VhdlParseError) as e:
                return None, str(e)
            for e in ents:
                if not name or e.name.lower() == name.lower():
                    return e, ""
        if not core.get("sources"):
            return None, tr("No source file yet.")
        return None, tr("Entity '{0}' not found in the core sources").format(name)

    def refresh(self):
        self._filling = True
        core = self.d.get("core") or {}
        self.entity_ed.setText(core.get("entity", ""))
        self.if_ed.setText(str(core.get("if", "")))
        self.src_list.clear()
        for s in core.get("sources", []):
            self.src_list.addItem(s)
        ent, msg = self.entity()
        named = ent is not None and not core.get("entity")
        if named:                       # the first entity of the file names the core
            core["entity"] = ent.name
            self.entity_ed.setText(ent.name)
        self.status_lbl.setText(msg if ent is None else tr("{0}: {1} generics, {2} ports").format(
            ent.name, len(ent.generics), len(ent.ports)))
        self.gen.setRowCount(0)
        self.ports.setRowCount(0)
        if ent is not None:
            gens = core.get("generics") or {}
            for g in ent.generics:
                r = self.gen.rowCount()
                self.gen.insertRow(r)
                rng = "" if g.range_low is None or g.kind == "std_logic_vector" else f"{g.range_low} .. {g.range_high}"
                for c, v in enumerate((g.name, g.type_text, rng, g.default or "")):
                    self.gen.setItem(r, c, _cell(v, False))
                self.gen.setItem(r, 4, _cell(gens.get(g.name, "")))
            for pt in ent.ports:
                r = self.ports.rowCount()
                self.ports.insertRow(r)
                for c, v in enumerate((pt.name, pt.direction, pt.type_text)):
                    self.ports.setItem(r, c, _cell(v, False))
        self._filling = False
        if named:
            self.changed.emit()

    def _form(self):
        if self._filling:
            return
        core = self._core()
        core["entity"] = self.entity_ed.text().strip()
        if self.if_ed.text().strip():
            core["if"] = self.if_ed.text().strip()
        else:
            core.pop("if", None)
        self.changed.emit()

    def _gen_edited(self, item):
        if self._filling or item.column() != 4:
            return
        name = self.gen.item(item.row(), 0).text()
        gens = self._core().setdefault("generics", {})
        if item.text().strip():
            gens[name] = item.text().strip()
        else:
            gens.pop(name, None)
        self.changed.emit()

    def add_source(self):
        path, _ = QFileDialog.getOpenFileName(self, tr("Core VHDL source"), self.ed.base_dir,
                                              tr("VHDL (*.vhd *.vhdl);;All files (*)"))
        if path:
            rel = os.path.relpath(path, self.ed.base_dir) if self.ed.base_dir else path
            self._core().setdefault("sources", []).append(rel.replace(os.sep, "/"))
            self.refresh()
            self.changed.emit()

    def remove_source(self):
        r = self.src_list.currentRow()
        srcs = self._core().get("sources", [])
        if 0 <= r < len(srcs):
            srcs.pop(r)
            self.refresh()
            self.changed.emit()


class _ListTable(QWidget):
    """A table bound to a list of dicts in the definition, with add / remove buttons."""

    changed = Signal()

    def __init__(self, title, cols, key, note=None):
        super().__init__()
        self.cols, self.key, self.d = cols, key, None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        head = QHBoxLayout()
        head.addWidget(ui.label(title, "section"))
        head.addStretch(1)
        head.addWidget(ui.button(tr("Add"), "plus", "ghost", self.add))
        head.addWidget(ui.button(tr("Remove"), None, "ghost", self.remove))
        lay.addLayout(head)
        if note:
            lay.addWidget(ui.label(note, "muted", wrap=True))
        self.table = _table([c[1] for c in cols], len(cols) - 1)
        lay.addWidget(self.table)
        self._filling = False
        self.table.itemChanged.connect(self._edited)

    def rows(self):
        return self.d.setdefault(self.key, [])

    def fill(self, d):
        self.d = d
        self._filling = True
        self.table.setRowCount(0)
        for row in d.get(self.key, []) or []:
            r = self.table.rowCount()
            self.table.insertRow(r)
            for c, (k, _, get) in enumerate(self.cols):
                self.table.setItem(r, c, _cell(get(row) if get else row.get(k, "")))
        self._filling = False

    def _edited(self, item):
        if self._filling:
            return
        row = self.rows()[item.row()]
        k, _, _ = self.cols[item.column()]
        self.set_value(row, k, item.text().strip())
        self.changed.emit()

    def set_value(self, row, k, text):
        if text == "":
            row.pop(k, None)
        else:
            row[k] = text

    def add(self):
        self.rows().append(self.new_row())
        self.fill(self.d)
        self.table.selectRow(self.table.rowCount() - 1)
        self.changed.emit()

    def new_row(self):
        return {}

    def remove(self):
        r = self.table.currentRow()
        if 0 <= r < len(self.rows()):
            self.rows().pop(r)
            self.fill(self.d)
            self.changed.emit()


def _num(text):
    try:
        return int(str(text), 0)
    except ValueError:
        return text


class _ParamTable(_ListTable):
    def set_value(self, row, k, text):
        if k in ("min", "max", "default"):
            if k == "default" and row.get("type") == "bool":
                row[k] = text.lower() in ("1", "true", "yes", "evet")
            else:
                row[k] = _num(text)
        elif k == "type":
            row[k] = "bool" if text.lower().startswith("b") else "int"
        else:
            super().set_value(row, k, text)

    def new_row(self):
        n = len(self.rows()) + 1
        return {"name": f"P{n}", "type": "int", "min": 0, "max": 1, "default": 0, "desc": ""}


class _CheckTable(_ListTable):
    def set_value(self, row, k, text):
        if k in ("en", "tr"):
            msg = row.get("msg")
            msg = dict(msg) if isinstance(msg, dict) else {"en": str(msg or "")}
            msg[k] = text
            row["msg"] = msg
        else:
            super().set_value(row, k, text)

    def new_row(self):
        return {"expr": "1", "msg": {"en": "", "tr": ""}}


def _msg(lang):
    return lambda row: W.message(row.get("msg", ""), lang) if isinstance(row.get("msg"), dict) or lang == "en" else ""


class ParamsStep(_Step):
    def __init__(self, editor):
        super().__init__(editor)
        self.lay.addWidget(ui.note(tr("Parameters are the settings of each IP instance (what the user picks when "
                                      "adding it); derived values and checks are formulas over them. Expressions: "
                                      "+ - * // % << >> & | ^, comparisons, and / or / not, a if c else b, min, max.")))
        self.params = _ParamTable(tr("Parameters"), [
            ("name", tr("Name"), None), ("type", tr("Type (int / bool)"), lambda r: r.get("type", "int")),
            ("min", tr("Min"), None), ("max", tr("Max"), None), ("default", tr("Default"), None),
            ("desc", tr("Description"), None)], "parameters")
        self.derived = _ListTable(tr("Derived values"), [("name", tr("Name"), None), ("expr", tr("Formula"), None),
                                                         ("desc", tr("Description"), None)], "derived")
        self.checks = _CheckTable(tr("Checks"), [("expr", tr("Must hold"), None), ("en", tr("Message (English)"), _msg("en")),
                                                 ("tr", tr("Message (Turkish)"), _msg("tr"))], "checks",
                                  tr("A setting for which a check does not hold is refused with its message."))
        for t in (self.params, self.derived, self.checks):
            self.lay.addWidget(t, 2 if t is self.params else 1)
            t.changed.connect(self.changed.emit)

    def refresh(self):
        for t in (self.params, self.derived, self.checks):
            t.fill(self.d)


class _ConnTable(_ListTable):
    def set_value(self, row, k, text):
        if k == "to":
            parts = [x.strip() for x in text.split(",") if x.strip()]
            row["to"] = parts[0] if len(parts) == 1 else parts
        else:
            super().set_value(row, k, text)

    def new_row(self):
        return {"from": "", "to": ""}


class _PinTable(_ListTable):
    def set_value(self, row, k, text):
        if k == "width":
            row[k] = _num(text)
        elif k == "dir":
            row[k] = "out" if text.lower().startswith("o") else "in"
        else:
            super().set_value(row, k, text)

    def new_row(self):
        return {"name": f"pin{len(self.rows())}", "dir": "out", "width": 1, "desc": ""}


class EndpointDelegate(QStyledItemDelegate):
    """Editable drop-down of the endpoints of this configuration: sources in From, destinations in To."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.ends = {}

    def createEditor(self, parent, option, index):
        cb = QComboBox(parent)
        cb.setEditable(True)
        want = "src" if index.column() == 0 else "dst"
        items = sorted(k for k, v in self.ends.items() if v[0] == want)
        if want == "src":
            items += ["const.0", "const.1"]
        cb.addItems(items)
        cb.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        return cb

    def setEditorData(self, editor, index):
        editor.setEditText(index.data() or "")

    def setModelData(self, editor, model, index):
        model.setData(index, editor.currentText().strip())


class ConnectStep(_Step):
    def __init__(self, editor):
        super().__init__(editor)
        head = QHBoxLayout()
        self.summary = ui.label("", "muted", wrap=True)
        head.addWidget(self.summary, 1)
        self.apply_btn = ui.button(tr("Apply suggestions"), "check", "ghost", self.apply,
                                   tr("Connect core ports by name (bus clock and reset too) and make the rest IP pins"))
        head.addWidget(self.apply_btn)
        self.lay.addLayout(head)
        self.diagram = WireDiagram()
        split = QSplitter(Qt.Orientation.Vertical)
        split.addWidget(self.diagram)
        low = QWidget()
        ll = QVBoxLayout(low)
        ll.setContentsMargins(0, 0, 0, 0)
        self.conns = _ConnTable(tr("Connections"), [
            ("from", tr("From"), None),
            ("to", tr("To (comma separated)"), lambda r: r.get("to") if isinstance(r.get("to"), str)
             else ", ".join(r.get("to") or [])),
            ("if", tr("Present when"), None), ("count", tr("Repeat (i)"), None)], "connect",
            tr("Endpoints: regs.<port>, core.<port>, pin.<name>, bus.aclk, bus.aresetn, const.<value>; a bit slice "
               "[msb:lsb] may follow. Unused outputs are warnings, undriven inputs errors."))
        self.pins = _PinTable(tr("IP pins"), [("name", tr("Name"), None), ("dir", tr("Direction (in / out)"), None),
                                              ("width", tr("Width"), None), ("if", tr("Present when"), None),
                                              ("desc", tr("Description"), None)], "pins")
        ll.addWidget(self.conns, 3)
        ll.addWidget(self.pins, 2)
        split.addWidget(low)
        split.setSizes([260, 420])
        self.lay.addWidget(split, 1)
        for t in (self.conns, self.pins):
            t.changed.connect(self.changed.emit)
        self.diagram.wireClicked.connect(lambda k: self.conns.table.selectRow(k))
        self.conns.table.itemSelectionChanged.connect(
            lambda: self.diagram.select(self.conns.table.currentRow()))
        self.delegate = EndpointDelegate(self)
        self.conns.table.setItemDelegateForColumn(0, self.delegate)
        self.conns.table.setItemDelegateForColumn(1, self.delegate)

    def refresh(self):
        inst = self.ed.inst
        self.conns.fill(self.d)
        self.pins.fill(self.d)
        self.diagram.set_data(self.d, inst)
        sug = suggestions(self.d, inst)
        self.apply_btn.setEnabled(bool(sug))
        self.delegate.ends = inst.ends if inst is not None else {}
        n = len(self.d.get("connect", []) or [])
        self.summary.setText(tr("{0} connections · {1} suggestions waiting").format(n, len(sug)) if sug
                             else tr("{0} connections").format(n))

    def apply(self):
        n = apply_suggestions(self.d, self.ed.inst)
        if n:
            self.changed.emit()


class CheckStep(_Step):
    def __init__(self, editor):
        super().__init__(editor)
        self.lay.addWidget(ui.note(tr("Settings for the check: the IP is built for these values exactly as the HDL "
                                      "Generator will build an instance.")))
        row = QHBoxLayout()
        self.form = QFormLayout()
        fw = QWidget()
        fw.setLayout(self.form)
        row.addWidget(fw, 1)
        col = QVBoxLayout()
        self.inst_ed = QLineEdit("ip0")
        self.inst_ed.setToolTip(tr("Instance name used for the check (the generated entity names)"))
        col.addWidget(ui.label(tr("Instance name"), "muted"))
        col.addWidget(self.inst_ed)
        self.save_btn = ui.button(tr("Save as IP"), "save", "primary", lambda *_: self.ed.page.save(),
                                  tr("Write the IP definition (register map, parameters, core, pins, connections)"))
        col.addWidget(self.save_btn)
        col.addStretch(1)
        row.addLayout(col)
        self.lay.addLayout(row)
        self.problems = QListWidget()
        self.problems.setMaximumHeight(120)
        self.lay.addWidget(self.problems)
        self.files = QTabWidget()
        self.regs_txt, self.top_txt = QPlainTextEdit(), QPlainTextEdit()
        for w_, name in ((self.top_txt, tr("AXI wrapper")), (self.regs_txt, tr("Register block"))):
            w_.setReadOnly(True)
            w_.setFont(theme.mono_font())
            self.files.addTab(w_, name)
        self.lay.addWidget(self.files, 1)
        self._edits = {}
        self.inst_ed.editingFinished.connect(self._values_changed)

    def refresh(self):
        try:
            params = T.parameters(self.d)
        except SpecError:
            params = []
        if [p["name"] for p in params] != list(self._edits):
            while self.form.rowCount():
                self.form.removeRow(0)
            self._edits = {}
            for p in params:
                e = QLineEdit(str(self.ed.preview.get(p["name"], p["default"])))
                e.setToolTip(p["desc"] or p["name"])
                e.editingFinished.connect(self._values_changed)
                self.form.addRow(f"{p['name']}  ({p['min']} .. {p['max']})", e)
                self._edits[p["name"]] = e
        inst = self.ed.inst
        self.problems.clear()
        if inst is None:
            return
        t = theme.manager().tokens
        for msg in inst.errors:
            it = QListWidgetItem(msg)
            it.setForeground(QColor(t["danger"]))
            self.problems.addItem(it)
        for msg in inst.warnings:
            it = QListWidgetItem(msg)
            it.setForeground(QColor(t["warn_t"]))
            self.problems.addItem(it)
        if inst.ok:
            self.problems.addItem(QListWidgetItem(tr("No errors: {0}.vhd and {0}_regs.vhd are generated").format(inst.name)))
        self.regs_txt.setPlainText(inst.regs_vhdl)
        self.top_txt.setPlainText(inst.top_vhdl)

    def _values_changed(self):
        vals = {}
        for k, e in self._edits.items():
            vals[k] = e.text().strip()
        self.ed.preview = vals
        self.ed.inst_name = self.inst_ed.text().strip() or "ip0"
        self.changed.emit()


# ============================================================================ the step list
class IpSteps(QWidget):
    """Step list + step pages around the Register Map Editor's register page."""

    def __init__(self, page, regs_page):
        super().__init__()
        self.page = page
        self.template = None        # the IP definition (register map template dict) or None: plain map
        self.base_dir = ""
        self.preview = {}
        self.inst_name = "ip0"
        self.inst = None
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.steps = QListWidget()
        self.steps.setObjectName("StepList")
        self.steps.setFixedWidth(190)
        for k, name in enumerate(STEP_NAMES):
            it = QListWidgetItem(name)
            it.setData(Qt.ItemDataRole.UserRole, k)
            self.steps.addItem(it)
        self.stack = QStackedWidget()
        self.core_step, self.params_step = CoreStep(self), ParamsStep(self)
        self.connect_step, self.check_step = ConnectStep(self), CheckStep(self)
        for w_ in (self.core_step, self.params_step, regs_page, self.connect_step, self.check_step):
            self.stack.addWidget(w_)
        for s in (self.core_step, self.params_step, self.connect_step, self.check_step):
            s.changed.connect(self._changed)
        lay.addWidget(self.steps)
        lay.addWidget(self.stack, 1)
        self.steps.currentRowChanged.connect(self._open_step)
        self.set_template(None)

    # ------------------------------------------------------------ state
    def set_template(self, d, base_dir=""):
        """Show an IP definition (dict) or, with None, only the register page (a plain map)."""
        self.template = d
        self.base_dir = base_dir
        self.steps.setVisible(d is not None)
        if d is None:
            self.inst = None
            self.stack.setCurrentIndex(STEP_REGS)
            return
        try:
            self.preview = {p["name"]: p["default"] for p in T.parameters(d)}
        except SpecError:
            self.preview = {}
        self.rebuild()
        self.steps.setCurrentRow(STEP_CORE if d.get("core") is not None else STEP_REGS)

    def rebuild(self):
        """Build the instance for the preview values and refresh the marks and the open step."""
        if self.template is None:
            return
        self.inst = W.build(self.template, self.preview, self.inst_name, self.base_dir, language())
        probs = step_problems(self.inst)
        for k in range(5):
            it = self.steps.item(k)
            bad = bool(probs[k]) or (k == STEP_CONNECT and bool(self.inst.warnings))
            it.setText(("⚠  " if bad else "✓  ") + STEP_NAMES[k])
            it.setForeground(QColor(theme.manager().tokens["warn_t" if bad else "text"]))
            it.setToolTip("\n".join(probs[k]) if probs[k] else tr("No problems"))
        w_ = self.stack.currentWidget()
        if isinstance(w_, _Step):
            w_.refresh()

    def _open_step(self, row):
        if row < 0:
            return
        self.stack.setCurrentIndex(row)
        w_ = self.stack.currentWidget()
        if isinstance(w_, _Step):
            w_.refresh()

    def _changed(self):
        self.page.template_changed()
