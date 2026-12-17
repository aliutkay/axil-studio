"""IP editor steps of the Register Map Editor (owner-approved screens, 2026-12-17, D13 / D14).

An IP is a core (VHDL entity) plus a register map; AXIL Studio generates per instance the register block
and the AXI wrapper that joins it to the core with wires only (axil_studio/core/ipwrap.py). Everything is
set here, with no Python, and kept in the register map template file:

    Source -> Interface -> Registers -> Check and save

A step list on the left (each with an ok / warning mark, any step can be opened), the step on the right.
A plain register map (no IP keys) shows only the Registers step: the editor as it always was.
Source starts from the core's VHDL file (the entity is read, never typed). Interface gives every generic a
use and every port a role (clock, reset, register, IP pin, constant, not used); the roles are written to
the connection list, so the file format is unchanged. The wrapper diagram, the parameters and the raw
connection table are there too, closed at first (owner-approved direction, 2026-12-17).
"""

import math
import os
import re

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (QAbstractItemView, QButtonGroup, QComboBox, QFileDialog, QFormLayout, QFrame, QHBoxLayout,
                               QHeaderView, QLineEdit, QListWidget, QListWidgetItem, QPlainTextEdit, QRadioButton, QSplitter,
                               QScrollArea, QStackedWidget, QStyledItemDelegate, QTableWidget, QTableWidgetItem, QTabWidget,
                               QToolButton, QVBoxLayout, QWidget)

from axil_studio import theme, ui
from axil_studio.core import ipwrap as W
from axil_studio.core import regtemplate as T
from axil_studio.core import vhdlparse as VP
from axil_studio.core.axilgen import SpecError
from axil_studio.i18n import language, tr

STEP_SOURCE, STEP_IFACE, STEP_REGS, STEP_CHECK = range(4)
STEP_NAMES = (tr("Source"), tr("Interface"), tr("Registers"), tr("Check and save"))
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


# ============================================================================ port roles
# A core port's role is read from the connection list and written back to it: the file format stays
# the same (connect / pins / registers), the Interface step only shows one role per port.
ROLE_CLOCK, ROLE_RESET_N, ROLE_RESET = "clock", "reset_n", "reset"
ROLE_REG, ROLE_PIN, ROLE_CONST = "register", "pin", "const"
ROLE_UNUSED, ROLE_NONE, ROLE_CUSTOM = "unused", "none", "custom"
ROLE_NAMES = {ROLE_CLOCK: tr("Clock"), ROLE_RESET_N: tr("Reset (active low)"), ROLE_RESET: tr("Reset (active high)"),
              ROLE_REG: tr("Register"), ROLE_PIN: tr("IP pin"), ROLE_CONST: tr("Constant"),
              ROLE_UNUSED: tr("Not used"), ROLE_NONE: tr("Not connected"), ROLE_CUSTOM: tr("Custom (advanced)")}
BUS_OF_ROLE = {ROLE_CLOCK: "bus.aclk", ROLE_RESET_N: "bus.aresetn", ROLE_RESET: "bus.areset"}
NEW_REGISTER = "+new"


def _tos(c):
    return [c.get("to")] if isinstance(c.get("to"), str) else list(c.get("to") or [])


def port_links(d, key):
    """[(connection index, the other endpoint as written, sliced or repeated)] of core port `key`."""
    out = []
    for k, c in enumerate(d.get("connect", []) or []):
        f = str(c.get("from", ""))
        odd = bool(c.get("count"))
        if _strip_slice(f) == key:
            out += [(k, t, odd or f != key or _strip_slice(t) != t) for t in _tos(c)]
        else:
            out += [(k, f, odd or t != key or _strip_slice(f) != f) for t in _tos(c) if _strip_slice(t) == key]
    return out


def port_role(d, key, direction):
    """(role, [targets]) of core port `key`; direction is "dst" for a core input, "src" for an output."""
    links = port_links(d, key)
    if not links:
        return (ROLE_UNUSED if direction == "src" else ROLE_NONE), []
    others = [o for _, o, _ in links]
    kinds = {o.split(".", 1)[0] for o in others}
    if any(odd for _, _, odd in links) or len(kinds) > 1:
        return ROLE_CUSTOM, others
    kind = kinds.pop()
    if kind == "bus" and len(others) == 1:
        role = {v: k for k, v in BUS_OF_ROLE.items()}.get(others[0])
        if role:
            return role, others
    if kind == "regs":
        return ROLE_REG, [o[5:] for o in others]
    if kind == "pin" and len(others) == 1:
        return ROLE_PIN, [others[0][4:]]
    if kind == "const" and len(others) == 1:
        return ROLE_CONST, [others[0][6:]]
    return ROLE_CUSTOM, others


def width_expr(d, core, port):
    """The width of core `port` as an expression over the IP parameters (generic map applied)."""
    m = re.fullmatch(r"\s*std_logic_vector\s*\((.+?)\s+(downto|to)\s+(.+)\)\s*", port.type_text, re.I)
    if not m:
        return 1
    hi, lo = (m.group(1), m.group(3)) if m.group(2).lower() == "downto" else (m.group(3), m.group(1))
    gens = {str(k).lower(): v for k, v in ((d.get("core") or {}).get("generics") or {}).items()}

    def sub(expr):
        def one(mo):
            g = core.generic(mo.group(0))
            if g is None:
                return mo.group(0)
            v = str(gens.get(g.name.lower(), g.default if g.default is not None else g.name))
            return v if re.fullmatch(r"\w+", v) else f"({v})"
        return re.sub(r"[A-Za-z_]\w*", one, expr)
    lo, hi = lo.strip(), hi.strip()
    one_less = re.fullmatch(r"(\w+)\s*-\s*1", hi)
    if lo == "0" and one_less:
        return sub(one_less.group(1))
    if lo.isdigit() and hi.isdigit():
        return int(hi) - int(lo) + 1
    return f"({sub(hi)}) - ({sub(lo)}) + 1"


def _unlink(d, key):
    """Remove core port `key` from every connection, and the pins nothing uses any more."""
    keep, dropped = [], set()
    for c in d.get("connect", []) or []:
        f = _strip_slice(c.get("from", ""))
        tos = _tos(c)
        if f == key:
            dropped |= {_strip_slice(t)[4:] for t in tos if t.startswith("pin.")}
            continue
        rest = [t for t in tos if _strip_slice(t) != key]
        if len(rest) != len(tos):
            if f.startswith("pin."):
                dropped.add(f[4:])
            if not rest:
                continue
            c = dict(c, to=rest[0] if len(rest) == 1 else rest)
        keep.append(c)
    d["connect"] = keep
    used = set()
    for c in keep:
        used.add(_strip_slice(c.get("from", "")))
        used |= {_strip_slice(t) for t in _tos(c)}
    d["pins"] = [p for p in d.get("pins", []) or []
                 if p.get("name") not in dropped or f"pin.{p.get('name')}" in used]


def _offset(text):
    try:
        return int(str(text), 0)
    except ValueError:
        return None


def add_register(d, port, direction, width):
    """Add a register with one field for core `port` (RO for a core output, RW for an input); returns
    the register block port it makes."""
    base = port.name[2:] if port.name.lower()[:2] in ("i_", "o_") else port.name
    name = re.sub(r"\W", "_", base).upper() or "REG"
    taken = {str(r.get("name", "")).upper() for r in d.get("registers", []) or []}
    n, k = name, 2
    while n in taken:
        n, k = f"{name}{k}", k + 1
    end = 0
    for r in d.get("registers", []) or []:
        off = _offset(r.get("offset", 0))
        if off is not None:
            count = _offset(r.get("count", 1)) or 1
            stride = _offset(r.get("stride", 4)) or 4
            end = max(end, off + count * stride)
    kind = "RO" if direction == "src" else "RW"
    d.setdefault("registers", []).append({"name": n, "offset": f"0x{end:02X}", "desc": "", "fields": [
        {"name": "VAL", "lsb": 0, "width": width, "kind": kind, "desc": ""}]})
    return f"{'i' if kind == 'RO' else 'o'}_{n.lower()}_val"


def set_port_role(d, inst, key, role, target=None):
    """Give core port `key` a role (with a target: register block port(s), pin name or constant).
    Returns True when a register was added (the register list must be shown again)."""
    direction = inst.ends[key][0]
    port = inst.core.port(key[5:])
    cond = (d.get("core") or {}).get("if")
    extra = {"if": cond} if cond else {}
    _unlink(d, key)
    conns = d.setdefault("connect", [])
    added = False
    if role in BUS_OF_ROLE:
        conns.append(dict({"from": BUS_OF_ROLE[role], "to": key}, **extra))
    elif role == ROLE_CONST:
        conns.append(dict({"from": f"const.{target if target not in (None, '') else 0}", "to": key}, **extra))
    elif role == ROLE_PIN:
        name = str(target or port.name).strip()
        if not any(p.get("name") == name for p in d.get("pins", []) or []):
            pin = {"name": name, "dir": "in" if direction == "dst" else "out",
                   "width": width_expr(d, inst.core, port), "desc": ""}
            if port.type_text.strip().lower() == "std_logic":
                pin["scalar"] = True
            d.setdefault("pins", []).append(dict(pin, **extra))
        conns.append(dict({"from": f"pin.{name}", "to": key} if direction == "dst"
                          else {"from": key, "to": f"pin.{name}"}, **extra))
    elif role == ROLE_REG:
        if target in (None, "", NEW_REGISTER):
            target = add_register(d, port, direction, width_expr(d, inst.core, port))
            added = True
        targets = [target] if isinstance(target, str) else list(target)
        if direction == "dst":
            conns.append(dict({"from": f"regs.{targets[0]}", "to": key}, **extra))
        else:
            tos = [f"regs.{t}" for t in targets]
            conns.append(dict({"from": key, "to": tos[0] if len(tos) == 1 else tos}, **extra))
    return added


def register_choices(inst, key):
    """Register block ports that fit core port `key` (opposite direction, same width)."""
    direction, w, _ = inst.ends[key]
    want = "src" if direction == "dst" else "dst"
    return sorted(k[5:] for k, (rd, rw, _) in inst.ends.items() if k.startswith("regs.") and rd == want and rw == w)


def generic_use(d, g):
    """"default" (the entity's default), "param" (set per instance: an IP parameter) or "value"."""
    v = ((d.get("core") or {}).get("generics") or {}).get(g.name)
    if v is None or str(v).strip() == "":
        return "default"
    if str(v) == g.name and any(p.get("name") == g.name for p in d.get("parameters", []) or []):
        return "param"
    return "value"


def set_generic_use(d, g, use, value=None):
    gens = d.setdefault("core", {}).setdefault("generics", {})
    if use == "default":
        gens.pop(g.name, None)
    elif use == "param":
        gens[g.name] = g.name
        if not any(p.get("name") == g.name for p in d.get("parameters", []) or []):
            if g.kind == "boolean":
                p = {"name": g.name, "type": "bool", "default": str(g.default).lower() == "true", "desc": ""}
            else:
                lo = g.range_low if g.range_low is not None else 0
                hi = g.range_high if g.range_high is not None else 0xFFFFFFFF
                dv = _offset(g.default) if g.default is not None else None
                p = {"name": g.name, "min": lo, "max": hi, "default": dv if dv is not None else lo, "desc": ""}
            d.setdefault("parameters", []).append(p)
    else:
        gens[g.name] = str(value if value not in (None, "") else (g.default or "0"))


def step_problems(inst):
    """{step: [messages]} of a built instance (errors sorted to the step they belong to)."""
    out = {s: [] for s in range(len(STEP_NAMES))}
    for msg in (inst.errors if inst else []):
        low = msg.lower()
        if "source" in low or "entity" in low or "no core" in low:
            s = STEP_SOURCE
        elif low.startswith("registers[") or ("register" in low and "regs." not in low):
            s = STEP_REGS
        else:
            s = STEP_IFACE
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
        top, bot = 34, h - 54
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
        pos["bus.areset"] = QPointF(rbox.left() - 24, bot + 40)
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
        for key in ("bus.aclk", "bus.aresetn", "bus.areset"):
            if key == "bus.areset" and not any(sa == key for _, sa, _ in self._edges()):
                continue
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


GENERATE_TEXT = {"wrapper": (tr("Wrapper + registers"), "<ip>.vhd  <ip>_regs.vhd"),
                 "regs": (tr("Register block + top skeleton"), "<ip>_regs.vhd  <top>.vhd")}


class SourceStep(_Step):
    """Step 1: the core's VHDL file. Empty, it only offers to choose (or drop) the file; the entity is
    read from the file, never typed."""

    def __init__(self, editor):
        super().__init__(editor)
        self.setAcceptDrops(True)
        # ---- IP card (moved here from the register page) and the Generate card, in both states
        top = QHBoxLayout()
        top.setSpacing(14)
        self.ip_slot = QVBoxLayout()
        self.ip_slot.setContentsMargins(0, 0, 0, 0)
        top.addLayout(self.ip_slot, 1)
        gen = ui.Card(margins=16, spacing=8)
        gen.lay.addWidget(ui.label(tr("GENERATE"), "section"))
        self.mode_group = QButtonGroup(self)
        self.mode_btns = {}
        for k, (text, files) in GENERATE_TEXT.items():
            rb = QRadioButton(text)
            rb.setToolTip(files)
            self.mode_group.addButton(rb)
            self.mode_btns[k] = rb
            row = QHBoxLayout()
            row.addWidget(rb)
            row.addStretch(1)
            row.addWidget(ui.label(files, "muted"))
            gen.lay.addLayout(row)
        tform = QFormLayout()
        self.top_ed = QLineEdit()
        self.top_ed.setPlaceholderText("ip0_top")
        self.top_ed.setToolTip(tr("Entity of the top skeleton (written once, then yours)"))
        tform.addRow(tr("Top entity"), self.top_ed)
        gen.lay.addLayout(tform)
        top.addWidget(gen, 1)
        self.lay.addLayout(top)
        self.mode_group.buttonClicked.connect(self._mode_clicked)
        self.top_ed.editingFinished.connect(self._top_edited)
        # ---- empty state
        self.empty = QFrame()
        self.empty.setObjectName("DropZone")
        self.empty.setMaximumWidth(720)
        self.empty.setMinimumSize(620, 230)
        el = QVBoxLayout(self.empty)
        el.setContentsMargins(32, 28, 32, 28)
        el.setSpacing(10)
        el.addStretch(1)
        title = ui.label(tr("Start from the core's VHDL file"), "cardTitle")
        title.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        sub = ui.label(tr("Its entity, generics and ports are read from the file. AXIL Studio then generates the "
                          "register block and the AXI wrapper around it."), "muted", wrap=True)
        sub.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        el.addWidget(title)
        el.addWidget(sub)
        brow = QHBoxLayout()
        brow.addStretch(1)
        brow.addWidget(ui.button(tr("Choose VHDL file…"), "folder", "primary", self.add_source))
        brow.addWidget(ui.button(tr("No core: register map only"), None, "ghost", self.no_core,
                                 tr("Edit a register map without a core (the editor as before)")))
        brow.addStretch(1)
        el.addLayout(brow)
        hint = ui.label(tr("or drop a .vhd file here"), "muted")
        hint.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        el.addWidget(hint)
        el.addStretch(1)
        self.empty_box = QWidget()
        eb = QVBoxLayout(self.empty_box)
        eb.addStretch(1)
        eb.addWidget(self.empty, 0, Qt.AlignmentFlag.AlignHCenter)
        eb.addStretch(2)
        self.lay.addWidget(self.empty_box, 1)
        # ---- loaded state
        self.loaded = QWidget()
        ll = QVBoxLayout(self.loaded)
        ll.setContentsMargins(0, 0, 0, 0)
        ll.setSpacing(10)
        ll.addWidget(ui.section(tr("Source files"), tr("Every VHDL file the core needs, in compile order. The "
                                                         "first file holds the core entity.")))
        srow = QHBoxLayout()
        self.src_list = QListWidget()
        self.src_list.setMaximumHeight(96)
        srow.addWidget(self.src_list, 1)
        col = QVBoxLayout()
        col.addWidget(ui.button(tr("Add file…"), "plus", "ghost", self.add_source, tr("Add a VHDL source of the core")))
        col.addWidget(ui.button(tr("Remove"), None, "ghost", self.remove_source))
        col.addStretch(1)
        srow.addLayout(col)
        ll.addLayout(srow)
        form = QFormLayout()
        self.entity_cb = QComboBox()
        self.entity_cb.setMinimumWidth(260)
        self.entity_cb.setToolTip(tr("The entities found in the files; the core is the one chosen here"))
        form.addRow(tr("Core entity"), self.entity_cb)
        ll.addLayout(form)
        self.card = ui.Card(margins=14)
        self.summary = ui.label("", "cardTitle")
        self.detail = ui.label("", "muted", wrap=True)
        self.card.lay.addWidget(self.summary)
        self.card.lay.addWidget(self.detail)
        ll.addWidget(self.card)
        nrow = QHBoxLayout()
        nrow.addStretch(1)
        self.next_btn = ui.button(tr("Next: interface"), "arrow", None, lambda *_: self.ed.go(STEP_IFACE))
        nrow.addWidget(self.next_btn)
        ll.addLayout(nrow)
        ll.addStretch(1)
        self.lay.addWidget(self.loaded, 1)
        self.filler = QWidget()          # no core of its own (blocks only): keep the cards at the top
        self.lay.addWidget(self.filler, 1)
        self.entity_cb.activated.connect(self._entity_chosen)

    def _core(self):
        return self.d.setdefault("core", {})

    def entities(self):
        """[(entity, file)] of every source, and an error text."""
        out = []
        for s in (self.d.get("core") or {}).get("sources", []):
            try:
                with open(os.path.join(self.ed.base_dir, s), encoding="utf-8") as fh:
                    out += [(e, s) for e in VP.parse_entities(fh.read())]
            except (OSError, VP.VhdlParseError) as e:
                return out, f"{s}: {e}"
        return out, ""

    def refresh(self):
        core = self.d.get("core") or {}
        has = bool(core.get("sources"))
        t = theme.manager().tokens
        mode = self.d.get("generate", "wrapper") or "wrapper"
        self._filling = True
        for k, rb in self.mode_btns.items():
            rb.setChecked(k == mode)
        self.top_ed.setText(str(self.d.get("top", "")))
        self.top_ed.setPlaceholderText(f"{self.ed.inst_name}_top")
        self.top_ed.setEnabled(mode == "regs")
        self._filling = False
        self.empty.setStyleSheet(f"#DropZone {{ border: 1.5px dashed {t['border']}; border-radius: 10px; }}")
        self.empty_box.setVisible(not has and "core" in self.d)
        self.loaded.setVisible(has)
        self.filler.setVisible(not has and "core" not in self.d)
        if not has:
            return
        self.src_list.clear()
        for s in core.get("sources", []):
            self.src_list.addItem(s)
        ents, err = self.entities()
        self.entity_cb.clear()
        for e, f in ents:
            self.entity_cb.addItem(f"{e.name}   ({f})", e.name)
        name = core.get("entity", "")
        idx = next((k for k, (e, _) in enumerate(ents) if e.name.lower() == name.lower()), -1)
        self.entity_cb.setCurrentIndex(idx)
        if idx < 0:
            self.summary.setText(tr("Choose the core entity") if ents else tr("No entity found"))
            self.detail.setText(err or (tr("Entity '{0}' is not in these files").format(name) if name else ""))
            return
        e = ents[idx][0]
        ins = sum(1 for p in e.ports if p.direction == "in")
        self.summary.setText(e.name)
        self.detail.setText(tr("{0} generics · {1} ports ({2} in, {3} out) · read from {4}").format(
            len(e.generics), len(e.ports), ins, len(e.ports) - ins, ents[idx][1]))

    def _mode_clicked(self, btn):
        if self._filling:
            return
        mode = next(k for k, b in self.mode_btns.items() if b is btn)
        if mode == "wrapper":
            self.d.pop("generate", None)
        else:
            self.d["generate"] = mode
        self.changed.emit()

    def _top_edited(self):
        if self._filling:
            return
        name = self.top_ed.text().strip()
        if name:
            self.d["top"] = name
        else:
            self.d.pop("top", None)
        self.changed.emit()

    def _entity_chosen(self, k):
        name = self.entity_cb.itemData(k)
        if name and name != self._core().get("entity"):
            self._core()["entity"] = name
            self.ed.core_chosen()

    def add_source(self):
        path, _ = QFileDialog.getOpenFileName(self, tr("Core VHDL source"), self.ed.base_dir,
                                              tr("VHDL (*.vhd *.vhdl);;All files (*)"))
        if path:
            self.add_path(path)

    def add_path(self, path):
        core = self._core()
        if not self.ed.base_dir or (not core.get("sources") and self.ed.page.origin is None):
            self.ed.base_dir = os.path.dirname(path)     # an unsaved IP lives next to its core
        try:
            rel = os.path.relpath(path, self.ed.base_dir).replace(os.sep, "/")
        except ValueError:                                  # another drive
            rel = path.replace(os.sep, "/")
        core = self._core()
        if rel not in core.setdefault("sources", []):
            core["sources"].append(rel)
        if not core.get("entity"):
            ents, _ = self.entities()
            if ents:
                core["entity"] = ents[0][0].name
        self.ed.core_chosen()

    def remove_source(self):
        r = self.src_list.currentRow()
        srcs = self._core().get("sources", [])
        if 0 <= r < len(srcs):
            srcs.pop(r)
            self.changed.emit()

    def no_core(self):
        self.ed.page.leave_ip()

    def dragEnterEvent(self, ev):
        if any(u.toLocalFile().lower().endswith((".vhd", ".vhdl")) for u in ev.mimeData().urls()):
            ev.acceptProposedAction()

    def dropEvent(self, ev):
        for u in ev.mimeData().urls():
            if u.toLocalFile().lower().endswith((".vhd", ".vhdl")):
                self.add_path(u.toLocalFile())


class Collapsible(QWidget):
    """A section that opens and closes: a title with an arrow and a short summary, then its content."""

    def __init__(self, title, content, expanded=False):
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        head = QHBoxLayout()
        self.btn = QToolButton()
        self.btn.setText(title)
        self.btn.setCheckable(True)
        self.btn.setAutoRaise(True)
        self.btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn.setStyleSheet("QToolButton { border: none; background: transparent; font-weight: 600; padding: 2px 0; }")
        self.summary = ui.label("", "muted")
        head.addWidget(self.btn)
        head.addWidget(self.summary, 1)
        lay.addLayout(head)
        self.content = content
        lay.addWidget(content)
        self.btn.toggled.connect(self._toggle)
        self.btn.setChecked(expanded)
        self._toggle(expanded)

    def _toggle(self, on):
        self.btn.setArrowType(Qt.ArrowType.DownArrow if on else Qt.ArrowType.RightArrow)
        self.content.setVisible(on)

    def open(self):
        self.btn.setChecked(True)


def _fit(table, rows_max=14):
    """Size a table to its rows (no scrolling inside the page's own scroll area)."""
    n = min(table.rowCount(), rows_max)
    h = table.horizontalHeader().height() + 2 * table.frameWidth()
    h += sum(table.rowHeight(r) for r in range(n)) if n else 28
    table.setFixedHeight(h + 2)
    table.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded if table.rowCount() > rows_max
                                     else Qt.ScrollBarPolicy.ScrollBarAlwaysOff)


GENERIC_USES = (("default", tr("Entity default")), ("param", tr("IP parameter")), ("value", tr("Fixed / expression")))
ROLE_TIP = {ROLE_CLOCK: "bus aclk", ROLE_RESET_N: "bus aresetn", ROLE_RESET: "not bus aresetn"}


class InterfaceStep(_Step):
    """Step 2: what the IP makes of the core. One row per generic (entity default, IP parameter or a
    fixed value / expression) and one row per port with its role (clock, reset, register, IP pin,
    constant, not used). The wrapper diagram, the parameters and the raw connection table are there
    for who needs them, closed at first."""

    def __init__(self, editor):
        super().__init__(editor)
        self.lay.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        body = QWidget()
        self.body = QVBoxLayout(body)
        self.body.setContentsMargins(12, 12, 12, 12)
        self.body.setSpacing(10)
        scroll.setWidget(body)
        self.lay.addWidget(scroll)
        head = QHBoxLayout()
        self.title = ui.label("", "cardTitle")
        self.counts = ui.label("", "muted")
        head.addWidget(self.title)
        head.addWidget(self.counts, 1)
        self.auto_btn = ui.button(tr("Assign roles automatically"), "check", "ghost", self.auto,
                                  tr("Clock and reset by name, register ports by name, the rest IP pins "
                                     "(only ports without a role)"))
        self.diag_btn = ui.button(tr("Diagram"), "wrapper", "ghost", None, tr("Show the AXI wrapper diagram"))
        self.diag_btn.setCheckable(True)
        head.addWidget(self.auto_btn)
        head.addWidget(self.diag_btn)
        self.body.addLayout(head)
        self.diagram = WireDiagram()
        self.diagram.setMinimumHeight(280)
        self.diagram.setVisible(False)
        self.diag_btn.toggled.connect(self.diagram.setVisible)
        self.body.addWidget(self.diagram)
        self.gen_sec = ui.section(tr("Generics"), tr("Entity default: the generic keeps its default. IP "
                                                           "parameter: set per instance by whoever adds the IP. "
                                                           "Fixed / expression: a number or a formula over the "
                                                           "IP parameters."))
        self.body.addWidget(self.gen_sec)
        self.gen = _table([tr("Generic"), tr("Type / range"), tr("Use"), tr("Value")], 3)
        self.gen.verticalHeader().setDefaultSectionSize(36)
        self.gen.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        self.gen.setColumnWidth(2, 200)         # the drop-down cells do not size the column
        self.body.addWidget(self.gen)
        self.port_sec = ui.section(tr("Ports"), tr("The role says where a port goes: the bus clock or reset, a "
                                                        "register field, an IP pin or a constant. Register makes the "
                                                        "field when the target is '+ new register'."))
        self.body.addWidget(self.port_sec)
        self.ports = _table([tr("Port"), tr("Direction"), tr("Width"), tr("Role"), tr("Target")], 4)
        self.ports.verticalHeader().setDefaultSectionSize(36)
        self.ports.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        self.ports.setColumnWidth(3, 200)
        self.body.addWidget(self.ports)
        # the cores of imported blocks, one below the other (their wiring comes from the block's file)
        self.block_box = QVBoxLayout()
        self.block_box.setSpacing(10)
        self.body.addLayout(self.block_box)
        self._block_widgets = []
        # parameters, derived values, checks
        pw = QWidget()
        pl = QVBoxLayout(pw)
        pl.setContentsMargins(18, 0, 0, 0)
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
            pl.addWidget(t)
        self.param_sec = Collapsible(tr("Parameters, derived values and checks"), pw)
        self.body.addWidget(self.param_sec)
        # advanced
        aw = QWidget()
        al = QVBoxLayout(aw)
        al.setContentsMargins(18, 0, 0, 0)
        form = QFormLayout()
        self.if_ed = QLineEdit()
        self.if_ed.setPlaceholderText(tr("always"))
        self.if_ed.setToolTip(tr("Expression: the core is left out when it is false (e.g. NIN > 0)"))
        form.addRow(tr("Core present when"), self.if_ed)
        al.addLayout(form)
        self.conns = _ConnTable(tr("Connections"), [
            ("from", tr("From"), None),
            ("to", tr("To (comma separated)"), lambda r: r.get("to") if isinstance(r.get("to"), str)
             else ", ".join(r.get("to") or [])),
            ("if", tr("Present when"), None), ("count", tr("Repeat (i)"), None)], "connect",
            tr("Endpoints: regs.<port>, core.<port>, pin.<name>, bus.aclk, bus.aresetn, bus.areset, const.<value>; "
               "a bit slice [msb:lsb] may follow. Unused outputs are warnings, undriven inputs errors."))
        self.pins = _PinTable(tr("IP pins"), [("name", tr("Name"), None), ("dir", tr("Direction (in / out)"), None),
                                              ("width", tr("Width"), None), ("if", tr("Present when"), None),
                                              ("desc", tr("Description"), None)], "pins")
        al.addWidget(self.conns)
        al.addWidget(self.pins)
        self.adv_sec = Collapsible(tr("Advanced: conditional core, IP pins and connections"), aw)
        self.body.addWidget(self.adv_sec)
        self.body.addStretch(1)
        for t in (self.params, self.derived, self.checks, self.conns, self.pins):
            t.changed.connect(self.changed.emit)
        self.delegate = EndpointDelegate(self)
        self.conns.table.setItemDelegateForColumn(0, self.delegate)
        self.conns.table.setItemDelegateForColumn(1, self.delegate)
        self.diagram.wireClicked.connect(self._wire_clicked)
        self.conns.table.itemSelectionChanged.connect(lambda: self.diagram.select(self.conns.table.currentRow()))
        self.if_ed.editingFinished.connect(self._if_edited)
        self.gen.itemChanged.connect(self._gen_value_edited)
        self.ports.itemChanged.connect(self._target_edited)

    # ------------------------------------------------------------ fill
    def refresh(self):
        inst, d = self.ed.inst, self.d
        core = inst.core if inst is not None else None
        self._filling = True
        n_cores = len(inst.cores) if inst is not None else 0
        self.title.setText((core.name if core is not None else tr("No core")) if n_cores < 2
                           else tr("{0} cores").format(n_cores))
        if core is not None:
            roles = [port_role(d, f"core.{p.name}", inst.ends.get(f"core.{p.name}", ("dst",))[0])[0]
                     for p in core.ports]
            open_ = sum(1 for r in roles if r == ROLE_NONE)
            self.counts.setText(tr("{0} generics · {1} ports").format(len(core.generics), len(core.ports))
                                + (tr(" · {0} ports without a role").format(open_) if open_ else ""))
        elif n_cores:
            self.counts.setText(tr("{0} blocks").format(n_cores))
        else:
            self.counts.setText(tr("Choose the core's VHDL file in the Source step."))
        own = core is not None or not n_cores     # blocks only: no tables of its own core
        for w_ in (self.gen_sec, self.gen, self.port_sec, self.ports):
            w_.setVisible(own)
        self._fill_generics(core)
        self._fill_ports(inst, core)
        self._fill_blocks(inst)
        self.if_ed.setText(str((d.get("core") or {}).get("if", "")))
        for t in (self.params, self.derived, self.checks, self.conns, self.pins):
            t.fill(d)
            _fit(t.table, 10)
        self.param_sec.summary.setText(tr("{0} parameters · {1} derived · {2} checks").format(
            len(d.get("parameters", []) or []), len(d.get("derived", []) or []), len(d.get("checks", []) or [])))
        self.adv_sec.summary.setText(tr("{0} connections · {1} pins").format(
            len(d.get("connect", []) or []), len(d.get("pins", []) or [])))
        self.diagram.set_data(d, inst)
        self.delegate.ends = inst.ends if inst is not None else {}
        self.auto_btn.setEnabled(bool(suggestions(d, inst)))
        self._filling = False

    def _fill_generics(self, core):
        self.gen.setRowCount(0)
        for g in (core.generics if core is not None else []):
            r = self.gen.rowCount()
            self.gen.insertRow(r)
            rng = "" if g.range_low is None or g.kind == "std_logic_vector" else f" {g.range_low} .. {g.range_high}"
            self.gen.setItem(r, 0, _cell(g.name, False))
            self.gen.setItem(r, 1, _cell(g.type_text.split(" range")[0] + rng, False))
            use = generic_use(self.d, g)
            cb = QComboBox()
            for k, text in GENERIC_USES:
                cb.addItem(text, k)
            cb.setCurrentIndex([k for k, _ in GENERIC_USES].index(use))
            cb.currentIndexChanged.connect(lambda _i, g=g, cb=cb: self._use_changed(g, cb.currentData()))
            self.gen.setCellWidget(r, 2, cb)
            val = (self.d.get("core") or {}).get("generics", {}).get(g.name)
            shown = tr("{0} (default)").format(g.default) if use == "default" else str(val)
            self.gen.setItem(r, 3, _cell(shown, use == "value"))
        _fit(self.gen)

    def _fill_ports(self, inst, core):
        self.ports.setRowCount(0)
        t = theme.manager().tokens
        for p in (core.ports if core is not None else []):
            key = f"core.{p.name}"
            if key not in inst.ends:
                continue
            direction, w, _ = inst.ends[key]
            role, targets = port_role(self.d, key, direction)
            r = self.ports.rowCount()
            self.ports.insertRow(r)
            self.ports.setItem(r, 0, _cell(p.name, False))
            self.ports.setItem(r, 1, _cell(p.direction, False))
            self.ports.setItem(r, 2, _cell(width_expr(self.d, core, p), False))
            cb = QComboBox()
            opts = ([ROLE_CLOCK, ROLE_RESET_N, ROLE_RESET] if direction == "dst" and w == 1 else [])
            opts += [ROLE_REG, ROLE_PIN] + ([ROLE_CONST] if direction == "dst" else [ROLE_UNUSED])
            if role not in opts:
                opts.insert(0, role)
            for k in opts:
                cb.addItem(ROLE_NAMES[k], k)
            cb.setCurrentIndex(opts.index(role))
            cb.currentIndexChanged.connect(lambda _i, key=key, cb=cb: self._role_changed(key, cb.currentData()))
            self.ports.setCellWidget(r, 3, cb)
            if role == ROLE_REG:
                tc = QComboBox()
                choices = register_choices(inst, key)
                if len(targets) > 1:
                    tc.addItem(", ".join(targets), targets)
                for c in choices:
                    tc.addItem(c, c)
                tc.addItem(tr("+ new register"), NEW_REGISTER)
                cur = next((k for k in range(tc.count()) if tc.itemData(k) == (targets if len(targets) > 1
                                                                                  else targets[0])), 0)
                tc.setCurrentIndex(cur)
                tc.currentIndexChanged.connect(lambda _i, key=key, tc=tc: self._role_changed(key, ROLE_REG,
                                                                                         tc.currentData()))
                self.ports.setCellWidget(r, 4, tc)
                self.ports.setItem(r, 4, _cell("", False))
            else:
                text = ROLE_TIP.get(role) or ", ".join(targets)
                it = _cell(text, role in (ROLE_PIN, ROLE_CONST))
                if role == ROLE_NONE:
                    it.setText(tr("choose a role"))
                    it.setForeground(QColor(t["warn_t"]))
                elif role == ROLE_CUSTOM:
                    it.setToolTip(tr("Edit it under Advanced: connections"))
                elif role in (ROLE_CLOCK, ROLE_RESET_N, ROLE_RESET, ROLE_UNUSED):
                    it.setForeground(QColor(t["muted"]))
                self.ports.setItem(r, 4, it)
            self.ports.item(r, 0).setData(Qt.ItemDataRole.UserRole, key)
        _fit(self.ports, 40)

    def _fill_blocks(self, inst):
        for w_ in self._block_widgets:
            w_.setParent(None)
            w_.deleteLater()
        self._block_widgets = []
        if inst is None:
            return
        layout = {b["name"]: b for b in inst.blocks}
        peer = {}
        for src, dst in inst.nets:
            for a, b in ((src, dst), (dst, src)):
                if a[0] and a[0].startswith("core."):
                    other = b[0] if b[0] else f"const.{b[3]}"
                    peer.setdefault(a[0], []).append(other)
        t = theme.manager().tokens
        for label, ent, _gens in inst.cores:
            if not label:
                continue
            b = layout.get(label, {})
            head = QHBoxLayout()
            title = ui.label(f"u_{label}  ·  {ent.name}", "cardTitle")
            sub = ui.label(tr("block {0} · {1}").format(label, os.path.basename(b.get("src", ""))), "muted")
            box = QWidget()
            bl = QVBoxLayout(box)
            bl.setContentsMargins(0, 6, 0, 0)
            bl.setSpacing(4)
            head.addWidget(title)
            head.addWidget(sub, 1)
            bl.addLayout(head)
            tab = _table([tr("Port"), tr("Direction"), tr("Width"), tr("Connection")], 3)
            tab.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
            for p in ent.ports:
                key = f"core.{label}.{p.name}"
                if key not in inst.ends:
                    continue
                r = tab.rowCount()
                tab.insertRow(r)
                tab.setItem(r, 0, _cell(p.name, False))
                tab.setItem(r, 1, _cell(p.direction, False))
                tab.setItem(r, 2, _cell(inst.ends[key][1], False))
                others = peer.get(key, [])
                if others:
                    it = _cell(", ".join(o.replace("regs.", "").replace("bus.aclk", "AXI clock")
                                         .replace("bus.aresetn", "AXI reset (active low)") for o in others), False)
                elif key in inst.todo:
                    it = _cell(tr("TODO in the top skeleton"), False)
                    it.setForeground(QColor(t["muted"]))
                else:
                    it = _cell(tr("not connected"), False)
                    it.setForeground(QColor(t["warn_t"]))
                tab.setItem(r, 3, it)
            _fit(tab, 40)
            bl.addWidget(tab)
            self.block_box.addWidget(box)
            self._block_widgets.append(box)

    # ------------------------------------------------------------ edits
    def _role_changed(self, key, role, target=None):
        if self._filling or role in (ROLE_CUSTOM, ROLE_NONE):
            return
        if role == ROLE_PIN and target is None:
            target = key[5:]
        added = set_port_role(self.d, self.ed.inst, key, role, target)
        if added:
            self.ed.page.registers_from_template()
        self.changed.emit()

    def _target_edited(self, item):
        if self._filling or item.column() != 4:
            return
        key = self.ports.item(item.row(), 0).data(Qt.ItemDataRole.UserRole)
        direction = self.ed.inst.ends[key][0]
        role, _ = port_role(self.d, key, direction)
        if role in (ROLE_PIN, ROLE_CONST) and item.text().strip():
            set_port_role(self.d, self.ed.inst, key, role, item.text().strip())
            self.changed.emit()

    def _use_changed(self, g, use):
        if self._filling:
            return
        set_generic_use(self.d, g, use)
        self.changed.emit()

    def _gen_value_edited(self, item):
        if self._filling or item.column() != 3:
            return
        g = self.ed.inst.core.generic(self.gen.item(item.row(), 0).text())
        set_generic_use(self.d, g, "value", item.text().strip())
        self.changed.emit()

    def _if_edited(self):
        if self._filling:
            return
        core = self.d.setdefault("core", {})
        if self.if_ed.text().strip():
            core["if"] = self.if_ed.text().strip()
        else:
            core.pop("if", None)
        self.changed.emit()

    def _wire_clicked(self, k):
        self.adv_sec.open()
        self.conns.table.selectRow(k)

    def auto(self):
        if apply_suggestions(self.d, self.ed.inst):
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
        self._mode = "wrapper"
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
            it.setForeground(QColor(t["muted" if inst.mode == "regs" and ("TODO" in msg or "not used" in msg) else "warn_t"]))
            self.problems.addItem(it)
        if inst.ok:
            files = (f"{inst.name}_regs.vhd", f"{inst.top_name}.vhd") if inst.mode == "regs" \
                else (f"{inst.name}.vhd", f"{inst.name}_regs.vhd")
            self.problems.addItem(QListWidgetItem(tr("No errors: {0} and {1} are generated").format(*files)))
        if inst.mode == "regs":         # register block first, then the skeleton
            names = [(self.regs_txt, f"{inst.name}_regs.vhd"), (self.top_txt, tr("{0}.vhd (skeleton)").format(inst.top_name))]
        else:
            names = [(self.top_txt, f"{inst.name}.vhd"), (self.regs_txt, f"{inst.name}_regs.vhd")]
        if inst.mode != self._mode:
            self.files.clear()
            for w_, _n in names:
                self.files.addTab(w_, "")
            self._mode = inst.mode
        for k, (w_, n) in enumerate(names):
            self.files.setTabText(k, n)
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
        self.source_step, self.iface_step, self.check_step = SourceStep(self), InterfaceStep(self), CheckStep(self)
        for w_ in (self.source_step, self.iface_step, regs_page, self.check_step):
            self.stack.addWidget(w_)
        for s in (self.source_step, self.iface_step, self.check_step):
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
        card = getattr(self.page, "ipcard", None)
        if card is not None:            # the IP card: in the Source step of an IP, else on the register page
            if d is not None:
                self.source_step.ip_slot.addWidget(card)
            else:
                self.page.left_lay.insertWidget(0, card)
        if d is None:
            self.inst = None
            self.stack.setCurrentIndex(STEP_REGS)
            return
        try:
            self.preview = {p["name"]: p["default"] for p in T.parameters(d)}
        except SpecError:
            self.preview = {}
        self.rebuild()
        core = d.get("core")
        self.steps.setCurrentRow(STEP_REGS if core is None or d.get("blocks") else STEP_IFACE if core.get("sources")
                                 else STEP_SOURCE)

    def rebuild(self):
        """Build the instance for the preview values and refresh the marks and the open step."""
        if self.template is None:
            return
        self.inst = W.build(self.template, self.preview, self.inst_name, self.base_dir, language())
        probs = step_problems(self.inst)
        core = self.template.get("core")
        new_ip = core is not None and not core.get("sources") and not self.template.get("registers")
        tok = theme.manager().tokens
        for k in range(len(STEP_NAMES)):
            it = self.steps.item(k)
            warn = [w_ for w_ in self.inst.warnings if self.inst.mode != "regs" or not ("TODO" in w_ or "not used" in w_)]
            bad = bool(probs[k]) or (k == STEP_IFACE and bool(warn))
            if new_ip:                  # nothing to mark before the core file is chosen
                it.setText(("→  " if k == STEP_SOURCE else "○  ") + STEP_NAMES[k])
                it.setForeground(QColor(tok["text" if k == STEP_SOURCE else "muted"]))
                it.setToolTip(tr("Choose the core's VHDL file first") if k else "")
                continue
            it.setText(("⚠  " if bad else "✓  ") + STEP_NAMES[k])
            it.setForeground(QColor(tok["warn_t" if bad else "text"]))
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

    def go(self, step):
        self.steps.setCurrentRow(step)

    def core_chosen(self):
        """A core file / entity was chosen: build, give the ports their roles when none has one yet,
        and go on to the Interface step."""
        self.page.template_changed()
        if self.inst is not None and self.inst.core is not None and not (self.template.get("connect") or []):
            if apply_suggestions(self.template, self.inst):
                self.page.template_changed()
        self.go(STEP_IFACE if self.inst is not None and self.inst.core is not None else STEP_SOURCE)
