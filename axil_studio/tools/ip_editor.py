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
                               QHeaderView, QLabel, QLineEdit, QListWidget, QSizePolicy, QListWidgetItem, QPlainTextEdit, QRadioButton, QSplitter,
                               QScrollArea, QStackedWidget, QStyledItemDelegate, QTableWidget, QTableWidgetItem, QTabWidget,
                               QToolButton, QVBoxLayout, QWidget)

from axil_studio import icons, theme, ui
from axil_studio.core import axilgen as G
from axil_studio.core import ipwrap as W
from axil_studio.core import portparse as PP
from axil_studio.core import regtemplate as T
from axil_studio.core import vhdlparse as VP
from axil_studio.core.axilgen import SpecError
from axil_studio.i18n import language, tr
from axil_studio.tools import ip_widgets as PW

STEP_SOURCE, STEP_IFACE, STEP_REGS, STEP_CHECK = range(4)
STEP_NAMES = (tr("Source"), tr("Interface"), tr("Registers"), tr("Review"))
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
def _unplaced_core_port(item):
    """Core port endpoint of an unplaced entry (dict or FieldSpec), or ''."""
    return str(item.get("core_port", "") if isinstance(item, dict) else getattr(item, "core_port", "") or "")


def block_source_label(b):
    """Readable source label for a composite block layout/entry dict."""
    if not isinstance(b, dict):
        return ""
    if b.get("library") and b.get("ip"):
        return f"{os.path.basename(b['library'])} · {b['ip']}"
    if b.get("src"):
        return os.path.basename(b["src"])
    return tr("embedded")


def _core_parts(d, inst, key):
    """(label, entity, port_name, cond) for core endpoint `key` ('core.<p>' or 'core.<lbl>.<p>')."""
    rest = key[5:]
    if "." in rest:
        label, pname = rest.split(".", 1)
    else:
        label, pname = "", rest
    ent = next((e for lb, e, _g in (inst.cores if inst else ()) if lb == label), inst.core if inst else None)
    if label:
        cdict = next((c for c in (d.get("cores") or []) if c.get("name") == label), {})
        cond = cdict.get("if")
    else:
        cond = (d.get("core") or {}).get("if")
    return label, ent, pname, cond


def suggestions(d, inst):
    """[(kind, connection or pin dict, text)]: what to do with core ports that nothing connects.
    kind: "connect" (an existing register block port or the bus matches by name) or "pin"."""
    if inst is None:
        return []
    block_names = {b["name"] for b in (inst.blocks or [])}
    user_cores = [(lb, ent) for lb, ent, _ in inst.cores if not lb or lb not in block_names]
    if not user_cores:
        return []
    connected = set()
    for c in d.get("connect", []) or []:
        connected.add(_strip_slice(c.get("from", "")).lower())
        for t in ([c.get("to")] if isinstance(c.get("to"), str) else c.get("to", [])):
            connected.add(_strip_slice(t).lower())
    for u in d.get("unplaced", []) or []:
        cp = _strip_slice(_unplaced_core_port(u)).lower()
        if cp:
            connected.add(cp)
    for o in d.get("open", []) or []:
        connected.add(_strip_slice(o).lower())
    regs = {k: v for k, v in inst.ends.items() if k.startswith("regs.")}
    pins = {p.get("name", "").lower() for p in d.get("pins", []) or []}
    out = []
    for label, ent in user_cores:
        if ent is None:
            continue
        cond = (next((c.get("if") for c in (d.get("cores") or []) if c.get("name") == label), None)
                if label else (d.get("core") or {}).get("if"))
        extra = {"if": cond} if cond else {}
        for p in ent.ports:
            key = f"core.{label}.{p.name}" if label else f"core.{p.name}"
            if key.lower() in connected or key not in inst.ends:
                continue
            dr, w, _ = inst.ends[key]
            low = p.name.lower()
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
            else:
                pin_name = f"{label}_{p.name}" if label else p.name
                if pin_name.lower() not in pins:
                    pin = dict({"name": pin_name, "dir": "in" if dr == "dst" else "out",
                                "width": width_expr(d, ent, p, label),
                                "scalar": p.type_text.strip().lower() in ("std_logic", "std_ulogic"),
                                "desc": ""}, **extra)
                    conn = dict({"from": f"pin.{pin_name}", "to": key} if dr == "dst" else {"from": key, "to": f"pin.{pin_name}"},
                                **extra)
                    pins.add(pin_name.lower())
                    out.append(("pin", (pin, conn), tr("make pin {0}").format(pin_name)))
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
# A core port's role is read from the connection list (and unplaced / open lists) and written back to
# them: the file format stays the same (connect / pins / registers / unplaced), the Interface step
# only shows one role per port.
ROLE_CLOCK, ROLE_RESET_N, ROLE_RESET = "clock", "reset_n", "reset"
ROLE_REG, ROLE_PIN, ROLE_CONST = "register", "pin", "const"
ROLE_UNUSED, ROLE_NONE, ROLE_CUSTOM = "unused", "none", "custom"
ROLE_NAMES = {ROLE_CLOCK: tr("Clock"), ROLE_RESET_N: tr("Reset (active low)"), ROLE_RESET: tr("Reset (active high)"),
              ROLE_REG: tr("Register"), ROLE_PIN: tr("IP pin"), ROLE_CONST: tr("Constant"),
              ROLE_UNUSED: tr("Not used"), ROLE_NONE: tr("Not connected"), ROLE_CUSTOM: tr("Custom (advanced)")}
BUS_OF_ROLE = {ROLE_CLOCK: "bus.aclk", ROLE_RESET_N: "bus.aresetn", ROLE_RESET: "bus.areset"}
UNPLACED_TARGET = "__unplaced__"


def _tos(c):
    return [c.get("to")] if isinstance(c.get("to"), str) else list(c.get("to") or [])


def port_links(d, key):
    """[(connection index, the other endpoint as written, sliced or repeated)] of core port `key`."""
    out = []
    klow = key.lower()
    for k, c in enumerate(d.get("connect", []) or []):
        f = str(c.get("from", ""))
        odd = bool(c.get("count"))
        if _strip_slice(f).lower() == klow:
            out += [(k, t, odd or f.lower() != klow or _strip_slice(t) != t) for t in _tos(c)]
        else:
            out += [(k, f, odd or t.lower() != klow or _strip_slice(f) != f)
                    for t in _tos(c) if _strip_slice(t).lower() == klow]
    return out


def port_role(d, key, direction, unplaced=None):
    """(role, [targets]) of core port `key`; direction is "dst" for a core input, "src" for an output."""
    links = port_links(d, key)
    klow = key.lower()
    if not links:
        unp = d.get("unplaced", []) or [] if unplaced is None else unplaced
        if any(_strip_slice(_unplaced_core_port(u)).lower() == klow for u in unp):
            return ROLE_REG, []
        if klow in {str(x).lower() for x in (d.get("open") or [])}:
            return ROLE_UNUSED, []
        return ROLE_NONE, []
    others = [o for _, o, _ in links]
    kinds = {o.split(".", 1)[0].lower() for o in others}
    if any(odd for _, _, odd in links) or len(kinds) > 1:
        # multiple 32-bit slices of one wide port all wired to regs.* still show as Register
        if kinds == {"regs"} and not any(bool((d.get("connect") or [])[k].get("count")) for k, _, _ in links):
            return ROLE_REG, [_strip_slice(o)[5:] for o in others]
        return ROLE_CUSTOM, others
    kind = kinds.pop()
    if kind == "bus" and len(others) == 1:
        role = {v.lower(): k for k, v in BUS_OF_ROLE.items()}.get(others[0].lower())
        if role:
            return role, others
    if kind == "regs":
        return ROLE_REG, [o[5:] for o in others]
    if kind == "pin" and len(others) == 1:
        return ROLE_PIN, [others[0][4:]]
    if kind == "const" and len(others) == 1:
        return ROLE_CONST, [others[0][6:]]
    return ROLE_CUSTOM, others


def width_expr(d, core, port, label=""):
    """The width of core `port` as an expression over the IP parameters (generic map applied)."""
    m = re.fullmatch(r"\s*std_logic_vector\s*\((.+?)\s+(downto|to)\s+(.+)\)\s*", port.type_text, re.I)
    if not m:
        return 1
    hi, lo = (m.group(1), m.group(3)) if m.group(2).lower() == "downto" else (m.group(3), m.group(1))
    if label:
        cdict = next((c for c in (d.get("cores") or []) if c.get("name") == label), {})
    else:
        cdict = d.get("core") or {}
    gens = {str(k).lower(): v for k, v in (cdict.get("generics") or {}).items()}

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
    """Remove core port `key` from every connection, unplaced field, open marker, and unused pin.
    Returns (had_unplaced, dropped_pin_descs)."""
    klow = key.lower()
    keep, dropped = [], set()
    for c in d.get("connect", []) or []:
        f = _strip_slice(c.get("from", ""))
        tos = _tos(c)
        if f.lower() == klow:
            dropped |= {_strip_slice(t)[4:].lower() for t in tos if t.lower().startswith("pin.")}
            continue
        rest = [t for t in tos if _strip_slice(t).lower() != klow]
        if len(rest) != len(tos):
            if f.lower().startswith("pin."):
                dropped.add(f[4:].lower())
            if not rest:
                continue
            c = dict(c, to=rest[0] if len(rest) == 1 else rest)
        keep.append(c)
    d["connect"] = keep
    used = set()
    for c in keep:
        used.add(_strip_slice(c.get("from", "")).lower())
        used |= {_strip_slice(t).lower() for t in _tos(c)}
    pin_descs = {}
    kept_pins = []
    for p in d.get("pins", []) or []:
        pl = str(p.get("name", "")).lower()
        if pl in dropped and f"pin.{pl}" not in used:
            if p.get("desc"):
                pin_descs[pl] = p["desc"]
            continue
        kept_pins.append(p)
    d["pins"] = kept_pins
    unp = d.get("unplaced", []) or []
    kept_unp = [u for u in unp if _strip_slice(_unplaced_core_port(u)).lower() != klow]
    had_unp = len(kept_unp) != len(unp)
    if kept_unp:
        d["unplaced"] = kept_unp
    elif "unplaced" in d:
        d.pop("unplaced")
    if d.get("open"):
        rest_open = [o for o in d["open"] if _strip_slice(o).lower() != klow]
        if rest_open:
            d["open"] = rest_open
        else:
            d.pop("open", None)
    return had_unp, pin_descs


def remove_reg_endpoints(d, reg_ports):
    """Remove every `regs.<port>` in `reg_ports` (names with or without 'regs.' prefix) from
    `d["connect"]`. Returns `[(core_endpoint, reg_port)]` of core-to-register links that were removed."""
    drop = {(p if p.lower().startswith("regs.") else f"regs.{p}").lower() for p in reg_ports}
    if not drop:
        return []
    keep, removed = [], []
    for c in d.get("connect", []) or []:
        f = str(c.get("from", ""))
        fl = _strip_slice(f).lower()
        tos = _tos(c)
        if fl in drop:
            for t in tos:
                if _strip_slice(t).lower().startswith("core."):
                    removed.append((t, fl[5:]))
            continue
        rest = []
        for t in tos:
            tl = _strip_slice(t).lower()
            if tl in drop:
                if fl.startswith("core."):
                    removed.append((f, tl[5:]))
            else:
                rest.append(t)
        if not rest:
            continue
        if len(rest) != len(tos):
            c = dict(c, to=rest[0] if len(rest) == 1 else rest)
        keep.append(c)
    d["connect"] = keep
    return removed


def rename_reg_endpoints(d, mapping):
    """Rename register block endpoints in `d["connect"]`: `mapping` is `{old_port: new_port}`
    (names without 'regs.' prefix); bit slices are preserved."""
    if not mapping:
        return
    low = {k.lower(): v for k, v in mapping.items()}

    def sub(ep):
        base = _strip_slice(ep)
        if not base.lower().startswith("regs."):
            return ep
        repl = low.get(base[5:].lower())
        if repl is None:
            return ep
        tail = str(ep)[len(base):]
        return f"regs.{repl}{tail}"

    for c in d.get("connect", []) or []:
        if "from" in c:
            c["from"] = sub(c["from"])
        if isinstance(c.get("to"), str):
            c["to"] = sub(c["to"])
        elif isinstance(c.get("to"), list):
            c["to"] = [sub(t) for t in c["to"]]


def connect_core_to_reg(d, core_ep, reg_port, core_dir=None):
    """Wire `core_ep` (e.g. 'core.i_level' or 'core.timestamp[31:0]') to `regs.<reg_port>` in
    `d["connect"]`, removing any stale driver for the destination endpoint first."""
    reg_ep = reg_port if reg_port.lower().startswith("regs.") else f"regs.{reg_port}"
    to_core = (core_dir == "dst") if core_dir in ("src", "dst") else reg_ep[5:].lower().startswith("o_")
    cond = (d.get("core") or {}).get("if")
    extra = {"if": cond} if cond else {}
    conns = d.setdefault("connect", [])
    if to_core:
        # remove any existing driver of this exact core endpoint/slice
        target_low = core_ep.strip().lower()
        keep = []
        for c in conns:
            tos = _tos(c)
            rest = [t for t in tos if str(t).strip().lower() != target_low]
            if not rest:
                continue
            keep.append(dict(c, to=rest[0] if len(rest) == 1 else rest) if len(rest) != len(tos) else c)
        keep.append(dict({"from": reg_ep, "to": core_ep}, **extra))
        d["connect"] = keep
    else:
        # remove any existing driver of reg_ep, then attach reg_ep to core_ep
        remove_reg_endpoints(d, [reg_ep])
        conns = d.setdefault("connect", [])
        for c in conns:
            if str(c.get("from", "")).strip().lower() == core_ep.strip().lower() and c.get("if") == cond:
                tos = _tos(c)
                if reg_ep.lower() not in {str(t).strip().lower() for t in tos}:
                    tos.append(reg_ep)
                    c["to"] = tos[0] if len(tos) == 1 else tos
                return
        conns.append(dict({"from": core_ep, "to": reg_ep}, **extra))


def prune_core_links(d, valid_core_keys, label=""):
    """Drop connections, unused pins, open markers and unplaced fields that reference core ports not
    in `valid_core_keys` (case-insensitive) for `label` ('' = primary core, else 'cores[].name')."""
    valid = {k.lower() for k in valid_core_keys}
    pre = f"core.{label.lower()}." if label else "core."

    def stale_core(ep):
        base = _strip_slice(ep).lower()
        if label:
            return base.startswith(pre) and base not in valid
        return base.startswith("core.") and base.count(".") == 1 and base not in valid

    stale = set()
    for c in d.get("connect", []) or []:
        f = str(c.get("from", ""))
        if stale_core(f):
            stale.add(_strip_slice(f))
        for t in _tos(c):
            if stale_core(t):
                stale.add(_strip_slice(t))
    for u in d.get("unplaced", []) or []:
        cp = _unplaced_core_port(u)
        if cp and stale_core(cp):
            stale.add(_strip_slice(cp))
    for o in d.get("open", []) or []:
        if stale_core(o):
            stale.add(_strip_slice(o))
    for k in stale:
        _unlink(d, k)


def add_unplaced(d, inst, key):
    """Create unplaced bit field dict(s) for core port `key` (32-bit chunks when wider than 32 bits)
    and append them to `d["unplaced"]`."""
    direction, w, _ = inst.ends[key]
    label, ent, pname, _cond = _core_parts(d, inst, key)
    port = ent.port(pname)
    base = port.name[2:] if re.match(r"^[io]_.", port.name, re.I) else port.name
    stem_base = f"{label}_{base}" if label else base
    name = PP.field_name(stem_base)
    kind = "RO" if direction == "src" else "RW"
    src = f"{label or ent.name}.{port.name}"
    pieces = PP.split_width(w, 0)
    unp = d.setdefault("unplaced", [])
    taken = {str(u.get("name", "")).upper() for u in unp}
    added = []
    for k, lo, cw in pieces:
        stem = f"{name}_{k}" if len(pieces) > 1 else name
        fn, n = stem, 2
        while fn.upper() in taken:
            fn, n = f"{stem}_{n}", n + 1
        taken.add(fn.upper())
        bits = f"[{lo + cw - 1}:{lo}]" if len(pieces) > 1 else (f"[{w - 1}:0]" if w > 1 else "")
        cp = f"{key}[{lo + cw - 1}:{lo}]" if len(pieces) > 1 else key
        item = {"name": fn, "lsb": 0, "width": cw, "kind": kind, "reset": "0x0",
                "desc": f"{src}{bits}", "core_port": cp}
        unp.append(item)
        added.append(item)
    return added


def _offset(text):
    try:
        return int(str(text), 0)
    except ValueError:
        return None


def set_port_role(d, inst, key, role, target=None):
    """Give core port `key` a role (with a target: register block port(s) / UNPLACED_TARGET, pin name
    or constant). Returns True when the unplaced list changed (the Registers page must sync)."""
    direction = inst.ends[key][0]
    label, ent, pname, cond = _core_parts(d, inst, key)
    port = ent.port(pname)
    extra = {"if": cond} if cond else {}
    unp_changed, pin_descs = _unlink(d, key)
    conns = d.setdefault("connect", [])
    if role in BUS_OF_ROLE:
        conns.append(dict({"from": BUS_OF_ROLE[role], "to": key}, **extra))
    elif role == ROLE_CONST:
        conns.append(dict({"from": f"const.{target if target not in (None, '') else 0}", "to": key}, **extra))
    elif role == ROLE_PIN:
        default_pin = f"{label}_{port.name}" if label else port.name
        name = str(target or default_pin).strip()
        if not any(str(p.get("name", "")).lower() == name.lower() for p in d.get("pins", []) or []):
            desc = next(iter(pin_descs.values()), "")
            pin = {"name": name, "dir": "in" if direction == "dst" else "out",
                   "width": width_expr(d, ent, port, label), "desc": desc}
            if port.type_text.strip().lower() in ("std_logic", "std_ulogic"):
                pin["scalar"] = True
            d.setdefault("pins", []).append(dict(pin, **extra))
        conns.append(dict({"from": f"pin.{name}", "to": key} if direction == "dst"
                          else {"from": key, "to": f"pin.{name}"}, **extra))
    elif role == ROLE_REG:
        if target in (None, "", UNPLACED_TARGET):
            add_unplaced(d, inst, key)
            return True
        targets = [target] if isinstance(target, str) else list(target)
        if direction == "dst":
            conns.append(dict({"from": f"regs.{targets[0]}", "to": key}, **extra))
        else:
            tos = [f"regs.{t}" for t in targets]
            conns.append(dict({"from": key, "to": tos[0] if len(tos) == 1 else tos}, **extra))
    elif role == ROLE_UNUSED:
        opens = d.setdefault("open", [])
        if key.lower() not in {str(x).lower() for x in opens}:
            opens.append(key)
    return unp_changed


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


def _param_referenced(d, name):
    """True when parameter `name` is referenced anywhere in `d` outside `d["parameters"]`."""
    pat = re.compile(rf"\b{re.escape(name)}\b")

    def walk(v):
        if isinstance(v, str):
            return bool(pat.search(v))
        if isinstance(v, dict):
            return any(walk(x) for x in v.values())
        if isinstance(v, list):
            return any(walk(x) for x in v)
        return False

    return any(walk(v) for k, v in d.items() if k != "parameters")


def set_generic_use(d, g, use, value=None):
    gens = d.setdefault("core", {}).setdefault("generics", {})
    was_param = generic_use(d, g) == "param"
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
    if was_param and use != "param" and d.get("parameters") and not _param_referenced(d, g.name):
        rest = [p for p in d["parameters"] if p.get("name") != g.name]
        if rest:
            d["parameters"] = rest
        else:
            d.pop("parameters", None)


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


def entity_text(path, name):
    """(declaration text, line) of entity `name` in VHDL file `path` ("" when not found)."""
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            text = fh.read()
    except OSError:
        return "", 0
    m = re.search(rf"\bentity\s+{re.escape(name)}\s+is\b", text, re.I)
    if not m:
        return "", 0
    try:
        end = VP._find_entity_end(text, m.end())
    except VP.VhdlParseError:
        end = len(text)
    return text[m.start():end].strip(), text.count("\n", 0, m.start()) + 1


class _FileRow(QWidget):
    """One source file: index, path, its use and 'parsed'."""

    def __init__(self, idx, path, note, ok, on_remove):
        super().__init__()
        self.setObjectName("FileRow")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 6, 6, 6)
        lay.setSpacing(10)
        lay.addWidget(PW.mono_label(str(idx), True, 11))
        lay.addWidget(PW.mono_label(path, False, 12), 1)
        lay.addWidget(PW.mono_label(note, True, 11))
        st = PW.mono_label(tr("parsed") if ok else tr("not parsed"), False, 11)
        t = theme.manager().tokens
        st.setStyleSheet(f"color: {t['success'] if ok else t['danger']};")
        lay.addWidget(st)
        rm = QToolButton()
        rm.setText("×")
        rm.setAutoRaise(True)
        rm.setCursor(Qt.CursorShape.PointingHandCursor)
        rm.setStyleSheet(f"QToolButton {{ border: none; background: transparent; color: {theme.manager().tokens['muted']}; "
                         f"font-size: 14px; padding: 0 4px; }}")
        rm.setToolTip(tr("Remove"))
        rm.clicked.connect(on_remove)
        lay.addWidget(rm)
        self.setStyleSheet(f"#FileRow {{ background: {t['surface2']}; border: 1px solid {t['border']}; "
                           f"border-radius: 6px; }}")


class SourceStep(_Step):
    """Step 1: the core's VHDL files and the IP itself (prototype: IP, Generate and Files on the left,
    the entity declaration on the right)."""

    def __init__(self, editor):
        super().__init__(editor)
        self.setAcceptDrops(True)
        self.lay.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        wrap = QWidget()
        sl = QVBoxLayout(wrap)
        sl.setContentsMargins(18, 16, 18, 16)
        sl.setSpacing(14)
        sl.addWidget(PW.heading(tr("Source")))
        scroll.setWidget(wrap)
        self.lay.addWidget(scroll, 1)
        # ---- empty state: the drop zone
        self.empty = QFrame()
        self.empty.setObjectName("DropZone")
        self.empty.setMinimumHeight(230)
        el = QVBoxLayout(self.empty)
        el.setContentsMargins(24, 48, 24, 48)
        el.setSpacing(14)
        icon = QLabel()
        icon.setPixmap(icons.pixmap("file", 34, theme.manager().tokens["muted"]))
        icon.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        el.addWidget(icon)
        title = QLabel(tr("Drop VHDL files here"))
        title.setStyleSheet("font-size: 15px; font-weight: 600;")
        title.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        el.addWidget(title)
        brow = QHBoxLayout()
        brow.addStretch(1)
        brow.addWidget(ui.button(tr("Browse…"), None, "primary", self.add_source))
        brow.addWidget(ui.button(tr("Register map only"), None, None, self.no_core,
                                 tr("Edit a register map without a core (the editor as before)")))
        brow.addStretch(1)
        el.addLayout(brow)
        hint = PW.mono_label(".vhd  .vhdl", True, 11)
        hint.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        el.addWidget(hint)
        self.empty_box = QWidget()
        eb = QVBoxLayout(self.empty_box)
        eb.setContentsMargins(0, 0, 0, 0)
        eb.addWidget(self.empty)
        eb.addStretch(1)
        sl.addWidget(self.empty_box, 1)
        # ---- IP definition: two columns
        self.loaded = QWidget()
        cols = QHBoxLayout(self.loaded)
        cols.setContentsMargins(0, 0, 0, 0)
        cols.setSpacing(14)
        left = QVBoxLayout()
        left.setSpacing(14)
        self.ip_slot = QVBoxLayout()
        self.ip_slot.setContentsMargins(0, 0, 0, 0)
        left.addLayout(self.ip_slot)
        gen = PW.Box(16, 6)
        gen.lay.addWidget(PW.caption(tr("Generate")))
        gen.lay.addSpacing(4)
        self.mode_btns = {}
        for k, (text, files) in GENERATE_TEXT.items():
            rb = PW.ChoiceRow(text, files)
            rb.clicked.connect(lambda _c=False, k=k: self._mode_clicked(k))
            self.mode_btns[k] = rb
            gen.lay.addWidget(rb)
        left.addWidget(gen)
        self.files_box = PW.Box(16, 12)
        self.files_box.lay.addWidget(PW.caption(tr("Files")))
        self.file_rows = QVBoxLayout()
        self.file_rows.setSpacing(6)
        self.files_box.lay.addLayout(self.file_rows)
        add = ui.button(tr("Add file…"), None, None, self.add_source, tr("Add a VHDL source of the core"))
        arow = QHBoxLayout()
        arow.addWidget(add)
        arow.addStretch(1)
        self.files_box.lay.addLayout(arow)
        self.core_meta = QWidget()
        cml = QVBoxLayout(self.core_meta)
        cml.setContentsMargins(0, 6, 0, 0)
        cml.setSpacing(8)
        cml.addWidget(PW.caption(tr("Top entity")))
        self.entity_cb = QComboBox()
        self.entity_cb.setFont(theme.mono_font())
        self.entity_cb.setStyleSheet(PW.mono_css(12))
        self.entity_cb.setToolTip(tr("The entities found in the files; the core is the one chosen here"))
        cml.addWidget(self.entity_cb)
        trow, self.tiles = PW.tile_row([tr("Generics"), tr("Ports"), tr("Inputs"), tr("Outputs")])
        cml.addLayout(trow)
        self.files_box.lay.addWidget(self.core_meta)
        self.err_lbl = ui.label("", "muted", wrap=True)
        self.files_box.lay.addWidget(self.err_lbl)
        nrow = QHBoxLayout()
        nrow.addStretch(1)
        self.next_btn = ui.button(tr("Next"), None, "primary", lambda *_: self.ed.go(STEP_IFACE))
        nrow.addWidget(self.next_btn)
        self.files_box.lay.addLayout(nrow)
        left.addWidget(self.files_box)
        self.extra_box = PW.Box(16, 10)
        self.extra_box.lay.addWidget(PW.caption(tr("Additional cores")))
        self.extra_rows = QVBoxLayout()
        self.extra_rows.setSpacing(6)
        self.extra_box.lay.addLayout(self.extra_rows)
        earow = QHBoxLayout()
        earow.addWidget(ui.button(tr("Add core…"), None, None, self.browse_extra_core,
                                  tr("Attach another VHDL core entity under the same AXI4-Lite slave")))
        earow.addStretch(1)
        self.extra_box.lay.addLayout(earow)
        left.addWidget(self.extra_box)
        left.addStretch(1)
        lw = QWidget()
        lw.setLayout(left)
        lw.setMinimumWidth(300)
        cols.addWidget(lw, 1)
        self.decl_box = PW.Box(0, 0)
        self.decl_box.setMinimumWidth(260)
        band = QWidget()
        band.setObjectName("DeclBand")
        bl = QHBoxLayout(band)
        bl.setContentsMargins(14, 9, 14, 9)
        bl.addWidget(PW.caption(tr("Entity declaration")))
        bl.addStretch(1)
        self.decl_where = PW.mono_label("", True, 11)
        bl.addWidget(self.decl_where)
        self.decl_box.lay.addWidget(band)
        self.decl = QPlainTextEdit()
        self.decl.setReadOnly(True)
        self.decl.setFrameShape(QFrame.Shape.NoFrame)
        self.decl.setFont(theme.mono_font())
        self.decl.setProperty("mono", "true")
        self.decl.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.decl_box.lay.addWidget(self.decl, 1)
        self._band = band
        cols.addWidget(self.decl_box, 1)
        self.right_fill = QWidget()
        cols.addWidget(self.right_fill, 1)
        sl.addWidget(self.loaded, 1)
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
        extra_cores = self.d.get("cores") or []
        t = theme.manager().tokens
        mode = self.d.get("generate", "wrapper") or "wrapper"
        for k, rb in self.mode_btns.items():
            rb.setChecked(k == mode)
        self.empty.setStyleSheet(f"#DropZone {{ border: 1.5px dashed {t['border']}; border-radius: 10px; "
                                 f"background: {t['row_alt']}; }}")
        self._band.setStyleSheet(f"#DeclBand {{ background: {t['surface2']}; border-bottom: 1px solid {t['border']}; "
                                 f"border-top-left-radius: 8px; border-top-right-radius: 8px; }}")
        # Brand-new empty IP (core dict created by New IP, no files/regs/blocks yet): show drop zone
        fresh_ip = "core" in self.d and not has and not extra_cores and not self.d.get("registers") and not self.d.get("blocks")
        self.empty_box.setVisible(fresh_ip)
        self.loaded.setVisible(not fresh_ip)
        self.files_box.setVisible(True)
        self.core_meta.setVisible(has)
        self.decl_box.setVisible(has)
        self.right_fill.setVisible(not has)
        self.extra_box.setVisible(has or bool(extra_cores))
        self._refresh_extra_cores(extra_cores)
        if not has:
            while self.file_rows.count():
                w_ = self.file_rows.takeAt(0).widget()
                if w_ is not None:
                    w_.setParent(None)
                    w_.deleteLater()
            for tile in self.tiles.values():
                tile.set("—")
            self.err_lbl.setVisible(False)
            self.next_btn.setVisible(False)
            return
        self.next_btn.setVisible(True)
        while self.file_rows.count():
            w_ = self.file_rows.takeAt(0).widget()
            if w_ is not None:
                w_.setParent(None)
                w_.deleteLater()
        ents, err = self.entities()
        bad = err.split(":", 1)[0] if err else None
        name = core.get("entity", "")
        efile = next((f for e, f in ents if e.name.lower() == name.lower()), None)
        for k, s in enumerate(core.get("sources", [])):
            note = tr("core") if s == efile else ""
            self.file_rows.addWidget(_FileRow(k + 1, s, note, s != bad, lambda _c=False, k=k: self.remove_source(k)))
        self.entity_cb.clear()
        for e, f in ents:
            self.entity_cb.addItem(e.name, e.name)
        idx = next((k for k, (e, _) in enumerate(ents) if e.name.lower() == name.lower()), -1)
        self.entity_cb.setCurrentIndex(idx)
        self.err_lbl.setVisible(bool(err) or idx < 0)
        if idx < 0:
            self.err_lbl.setText(err or (tr("Entity '{0}' is not in these files").format(name) if name
                                         else tr("Choose the core entity") if ents else tr("No entity found")))
            for tile in self.tiles.values():
                tile.set("—")
            self.decl.setPlainText("")
            self.decl_where.setText("")
            return
        self.err_lbl.setText(err)
        e, f = ents[idx]
        ins = sum(1 for p in e.ports if p.direction == "in")
        for key, v in zip(self.tiles, (len(e.generics), len(e.ports), ins, len(e.ports) - ins)):
            self.tiles[key].set(v)
        text, line = entity_text(os.path.join(self.ed.base_dir, f), e.name)
        self.decl.setPlainText(text)
        self.decl_where.setText(f"{os.path.basename(f)}:{line}" if line else os.path.basename(f))

    def _refresh_extra_cores(self, extra_cores):
        while self.extra_rows.count():
            w_ = self.extra_rows.takeAt(0).widget()
            if w_ is not None:
                w_.setParent(None)
                w_.deleteLater()
        for k, c in enumerate(extra_cores):
            srcs = c.get("sources") or []
            path = srcs[-1] if srcs else ""
            ok = bool(path and os.path.isfile(os.path.join(self.ed.base_dir, path) if self.ed.base_dir else path))
            note = f"{c.get('name', '')} · {c.get('entity', '')}"
            if c.get("if"):
                note += f" (if {c['if']})"
            self.extra_rows.addWidget(_FileRow(k + 1, path, note, ok, lambda _c=False, idx=k: self.remove_extra_core(idx)))

    def browse_extra_core(self):
        path, _ = QFileDialog.getOpenFileName(self, tr("Additional VHDL core source"), self.ed.base_dir,
                                              tr("VHDL (*.vhd *.vhdl);;All files (*)"))
        if path:
            self.add_extra_core(path)

    def add_extra_core(self, path, name=None, entity=None, cond=""):
        """Attach an additional VHDL core under `d["cores"]`."""
        if not self.ed.base_dir or self.ed.page.origin is None:
            self.ed.base_dir = self.ed.base_dir or os.path.dirname(path)
        try:
            with open(path, encoding="utf-8") as fh:
                ents = VP.parse_entities(fh.read())
        except (OSError, VP.VhdlParseError):
            ents = []
        ent_name = entity or (ents[0].name if ents else os.path.splitext(os.path.basename(path))[0])
        try:
            rel = os.path.relpath(path, self.ed.base_dir).replace(os.sep, "/")
        except ValueError:
            rel = path.replace(os.sep, "/")
        taken = {c.get("name") for c in (self.d.get("cores") or [])} | {b.get("name") for b in (self.d.get("blocks") or [])}
        stem = re.sub(r"\W+", "_", (name or ent_name).lower()).strip("_") or "core"
        lbl, n = stem, 2
        while lbl in taken:
            lbl, n = f"{stem}{n}", n + 1
        entry = {"name": lbl, "entity": ent_name, "sources": [rel], "generics": {}}
        if cond:
            entry["if"] = cond
        self.d.setdefault("cores", []).append(entry)
        self.d["generate"] = "wrapper"
        self.ed.page.template_changed()
        if self.ed.inst is not None and apply_suggestions(self.d, self.ed.inst):
            self.ed.page.template_changed()
        self.ed.go(STEP_IFACE if self.ed.inst is not None else STEP_SOURCE)
        return lbl

    def remove_extra_core(self, idx):
        cores = self.d.get("cores") or []
        if 0 <= idx < len(cores):
            removed = cores.pop(idx)
            if removed.get("name"):
                prune_core_links(self.d, set(), label=removed["name"])
            if not cores:
                self.d.pop("cores", None)
            self.changed.emit()

    def _mode_clicked(self, mode):
        if mode == "wrapper":
            self.d.pop("generate", None)
        else:
            self.d["generate"] = mode
        for k, rb in self.mode_btns.items():
            rb.setChecked(k == mode)
        self.changed.emit()

    def _prune_to_current_entity(self):
        core = self._core()
        ents, _ = self.entities()
        name = str(core.get("entity", "")).lower()
        ent = next((e for e, _ in ents if e.name.lower() == name), None)
        if ent is None:
            core["entity"] = ents[0][0].name if ents else ""
            ent = ents[0][0] if ents else None
        valid_ports = {f"core.{p.name}" for p in ent.ports} if ent is not None else set()
        prune_core_links(self.d, valid_ports)
        if ent is None:
            core["generics"] = {}
        else:
            valid_gens = {g.name.lower() for g in ent.generics}
            core["generics"] = {k: v for k, v in (core.get("generics") or {}).items() if k.lower() in valid_gens}
        self.ed.page.sync_unplaced_from_template()

    def _entity_chosen(self, k):
        name = self.entity_cb.itemData(k)
        if name and name != self._core().get("entity"):
            self._core()["entity"] = name
            self._prune_to_current_entity()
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
        ents, _ = self.entities()
        cur = str(core.get("entity", "")).lower()
        if ents and (not cur or not any(e.name.lower() == cur for e, _ in ents)):
            core["entity"] = ents[0][0].name
            self._prune_to_current_entity()
        self.ed.core_chosen()

    def remove_source(self, r):
        srcs = self._core().get("sources", [])
        if 0 <= r < len(srcs):
            srcs.pop(r)
            self._prune_to_current_entity()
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


GENERIC_USES = (("default", tr("Default")), ("param", tr("IP parameter")), ("value", tr("Fixed")))
ROLE_TIP = {ROLE_CLOCK: "S_AXI_ACLK", ROLE_RESET_N: "S_AXI_ARESETN", ROLE_RESET: "not S_AXI_ARESETN"}
# prototype role names and colours
ROLE_LABEL = {ROLE_CLOCK: tr("AXI clock"), ROLE_RESET_N: tr("AXI reset, active low"),
              ROLE_RESET: tr("AXI reset, active high"), ROLE_REG: tr("Field"), "mem": tr("Memory"),
              ROLE_PIN: tr("Pin"), ROLE_CONST: tr("Constant"), ROLE_UNUSED: tr("Open"), ROLE_NONE: tr("Unassigned"),
              ROLE_CUSTOM: tr("Custom")}
ROLE_KIND = {ROLE_CLOCK: "axi", ROLE_RESET_N: "axi", ROLE_RESET: "axi", ROLE_REG: "reg", ROLE_PIN: "pin",
             ROLE_CONST: "dim", ROLE_UNUSED: "dim", ROLE_NONE: "none", ROLE_CUSTOM: "dim"}
PW.LEGEND[:] = [(tr("AXI clock / reset"), "axi"), (tr("Field"), "reg"), (tr("Memory"), "mem"), (tr("Pin"), "pin"),
                (tr("Constant / open"), "dim"), (tr("Unassigned"), "none")]


def field_names(spec, layout=()):
    """{register block port: "REG.FIELD"} of a register map (".VAL" left out); a register of an imported
    block is named "block.REG"."""
    out = {}
    for r in (spec.registers if spec is not None else []):
        name = r.name
        b = next((x for x in layout if x["base"] <= r.offset < x["base"] + x["size"]), None)
        if b is not None and name.upper().startswith(b["name"].upper() + "_"):
            name = f"{b['name']}.{name[len(b['name']) + 1:]}"
        for f in r.fields:
            if f.kind in G.KINDS:
                for pn in G.port_names(r, f):
                    out[pn] = name + ("" if f.name == "VAL" else "." + f.name)
    return out


def peer_role(others, todo):
    """(role, [targets]) of a block core port from the endpoints it is wired to."""
    if not others:
        return (ROLE_NONE if todo else ROLE_UNUSED), []
    o = others[0]
    if len(others) == 1 and o in BUS_OF_ROLE.values():
        return {v: k for k, v in BUS_OF_ROLE.items()}[o], others
    kinds = {x.split(".", 1)[0] for x in others}
    if kinds == {"regs"}:
        return ROLE_REG, [x[5:] for x in others]
    if kinds == {"pin"}:
        return ROLE_PIN, [x[4:] for x in others]
    if kinds == {"const"}:
        return ROLE_CONST, [x[6:] for x in others]
    return ROLE_CUSTOM, others


class _GroupCard(QFrame):
    """A port group under the schematic: a coloured top rule, a title with a count, the port names."""

    def __init__(self, title, subs, kind):
        super().__init__()
        self.setObjectName("GroupCard")
        self.kind = kind
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setMinimumWidth(60)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(6)
        head = QHBoxLayout()
        self.title = PW.caption(title)
        self.title.setProperty("role", None)
        self.count = PW.mono_label("0", True, 11)
        head.addWidget(self.title)
        head.addStretch(1)
        head.addWidget(self.count)
        lay.addLayout(head)
        row = QHBoxLayout()
        row.setSpacing(10)
        self.subs = []
        for name, skind in subs:
            col = QVBoxLayout()
            col.setSpacing(1)
            hd = None
            if name:
                hd = QWidget()
                hl = QHBoxLayout(hd)
                hl.setContentsMargins(0, 0, 0, 3)
                n1, n2 = QLabel(name), PW.mono_label("0", False, 11)
                for x in (n1, n2):
                    x.setStyleSheet(f"font-size: 11px; font-weight: 600; color: {PW.role_colors(skind)[0]};")
                hl.addWidget(n1)
                hl.addStretch(1)
                hl.addWidget(n2)
                hd.setStyleSheet(f"border-bottom: 2px solid {PW.role_colors(skind)[0]};")
                col.addWidget(hd)
                hd.n = n2
            items = QLabel()
            items.setFont(PW._mono(11))
            items.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
            items.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
            col.addWidget(items)
            col.addStretch(1)
            row.addLayout(col, 1)
            self.subs.append((hd, items))
        lay.addLayout(row, 1)

    def set(self, lists):
        t = theme.manager().tokens
        n = sum(len(x) for x in lists)
        self.count.setText(str(n))
        for (hd, items), names in zip(self.subs, lists):
            if hd is not None:
                hd.n.setText(str(len(names)))
            items.setText("\n".join(names) if names else "—")
            items.setStyleSheet(f"color: {t['text'] if names else t['faint']}; line-height: 140%;")
        warn = self.kind == "none" and n
        top = "#003087" if self.kind == "navy" else PW.role_colors(self.kind)[0]
        if self.kind == "navy" and theme.manager().dark:
            top = t["accent"]
        self.setStyleSheet(f"#GroupCard {{ background: {PW.role_colors('none')[1] if warn else t['surface']}; "
                           f"border: 1px solid {PW.role_colors('none')[2] if warn else t['border']}; "
                           f"border-top: 3px solid {top}; border-radius: 6px; }}")


class Inspector(QFrame):
    """The prototype's port inspector: the selected port, its role as a list of choices, the role's
    settings, and Advanced / Next unassigned."""

    def __init__(self, step):
        super().__init__()
        self.step = step
        self.setObjectName("Inspector")
        self.setFixedWidth(368)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        band = QWidget()
        band.setObjectName("InspBand")
        bl = QVBoxLayout(band)
        bl.setContentsMargins(14, 12, 14, 12)
        bl.setSpacing(4)
        hr = QHBoxLayout()
        hr.setSpacing(8)
        self.name = PW.mono_label("", False, 15, 600)
        self.dir = PW.mono_label("", True, 10)
        hr.addWidget(self.name)
        hr.addWidget(self.dir)
        hr.addStretch(1)
        bl.addLayout(hr)
        self.decl = PW.mono_label("", True, 11)
        self.decl.setWordWrap(True)
        bl.addWidget(self.decl)
        lay.addWidget(band)
        self._band = band
        body_scroll = QScrollArea()
        body_scroll.setWidgetResizable(True)
        body_scroll.setFrameShape(QFrame.Shape.NoFrame)
        body_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body = QWidget()
        self.body = QVBoxLayout(body)
        self.body.setContentsMargins(14, 4, 14, 12)
        self.body.setSpacing(4)
        body_scroll.setWidget(body)
        lay.addWidget(body_scroll, 1)
        self.opts = {}
        self.sections = []
        for title, keys in ((tr("AXI clock & reset"), (ROLE_CLOCK, ROLE_RESET_N, ROLE_RESET)),
                            (tr("Register map"), (ROLE_REG, "mem")),
                            (tr("External"), (ROLE_PIN, ROLE_CONST, ROLE_UNUSED))):
            cap = PW.caption(title)
            cap.setContentsMargins(0, 9, 0, 3)
            self.body.addWidget(cap)
            for k in keys:
                rb = PW.ChoiceRow(ROLE_LABEL[k], "", small=True)
                rb.clicked.connect(lambda _c=False, k=k: self._pick(k))
                self.body.addWidget(rb)
                self.opts[k] = rb
            self.sections.append((cap, keys))
        self.opts["mem"].setEnabled(False)
        self.opts["mem"].setToolTip(tr("Memory: not in this version"))
        # role settings
        self.extra = QWidget()
        xl = QVBoxLayout(self.extra)
        xl.setContentsMargins(0, 10, 0, 0)
        xl.setSpacing(8)
        self.extra_cap = PW.caption(tr("Field"))
        xl.addWidget(self.extra_cap)
        form = QFormLayout()
        form.setHorizontalSpacing(8)
        form.setVerticalSpacing(5)
        self.target_cb = QComboBox()
        self.target_cb.setFont(theme.mono_font())
        self.target_cb.setStyleSheet(PW.mono_css(12))
        self.target_ed = QLineEdit()
        self.target_ed.setFont(theme.mono_font())
        self.target_ed.setProperty("mono", "true")
        self.target_lbl = QLabel(tr("Field"))
        self.width_v = PW.mono_label("", False, 11)
        self.acc_v = PW.mono_label("", False, 11)
        form.addRow(self.target_lbl, self.target_cb)
        form.addRow(tr("Name"), self.target_ed)
        form.addRow(tr("Width"), self.width_v)
        form.addRow(tr("Access"), self.acc_v)
        self.form = form
        xl.addLayout(form)
        self.placed = PW.mono_label("", False, 11)
        self.placed.setWordWrap(True)
        xl.addWidget(self.placed)
        self.body.addWidget(self.extra)
        self.note = ui.label("", "muted", wrap=True)
        self.body.addWidget(self.note)
        self.body.addStretch(1)
        foot = QWidget()
        foot.setObjectName("InspFoot")
        fl = QHBoxLayout(foot)
        fl.setContentsMargins(14, 9, 14, 9)
        self.adv_btn = QToolButton()
        self.adv_btn.setText(tr("Advanced…"))
        self.adv_btn.setAutoRaise(True)
        self.adv_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.adv_btn.clicked.connect(step.open_advanced)
        self.next_btn = QToolButton()
        self.next_btn.setText(tr("Next unassigned"))
        self.next_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.next_btn.clicked.connect(step.next_open)
        fl.addWidget(self.adv_btn)
        step.auto_btn.setAutoRaise(True)
        step.auto_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        fl.addWidget(step.auto_btn)
        fl.addStretch(1)
        fl.addWidget(self.next_btn)
        lay.addWidget(foot)
        self._foot = foot
        self.key = None
        self._fill = False
        self.target_cb.activated.connect(self._target_picked)
        self.target_ed.editingFinished.connect(self._target_typed)
        self.retint()

    def retint(self):
        t = theme.manager().tokens
        self.setStyleSheet(f"#Inspector {{ background: {t['surface']}; border: 1px solid {t['border']}; "
                           f"border-radius: 8px; }}")
        self._band.setStyleSheet(f"#InspBand {{ background: {t['surface2']}; border-bottom: 1px solid {t['border']}; "
                                 f"border-top-left-radius: 8px; border-top-right-radius: 8px; }}")
        self._foot.setStyleSheet(f"#InspFoot {{ border-top: 1px solid {t['border']}; }}")
        self.next_btn.setStyleSheet(f"QToolButton {{ border: 1px solid {t['border']}; border-radius: 6px; "
                                    f"background: {t['surface']}; padding: 5px 10px; font-size: 12px; }} "
                                    f"QToolButton:hover {{ background: {t['hover']}; }}")
        for b in (self.adv_btn, self.step.auto_btn):
            b.setStyleSheet(f"QToolButton {{ border: none; background: transparent; color: {t['accent']}; "
                            f"font-size: 12px; }} QToolButton:disabled {{ color: {t['faint']}; }}")
        self.dir.setStyleSheet(f"border: 1px solid {t['border']}; border-radius: 8px; padding: 0 6px; "
                               f"background: {t['surface']}; color: {t['muted']}; {PW.mono_css(10)}")

    def show_port(self, info):
        """info: {key, name, dir, decl, role, targets, width, block, kind (in / out), w1}"""
        self.retint()
        self._fill = True
        self.key = info["key"] if info else None
        if not info:
            self.name.setText(tr("No port"))
            self.dir.setText("")
            self.decl.setText("")
            for rb in self.opts.values():
                rb.setVisible(False)
            for cap, _k in self.sections:
                cap.setVisible(False)
            self.extra.setVisible(False)
            self.note.setText("")
            self._fill = False
            return
        role, is_in, w1 = info["role"], info["dir"] == "in", info["w1"]
        self.name.setText(info["name"])
        self.dir.setText(info["dir"])
        self.decl.setText(info["decl"])
        allowed = ({ROLE_CLOCK, ROLE_RESET_N, ROLE_RESET} if is_in and w1 else set()) | {ROLE_REG, "mem", ROLE_PIN}
        allowed |= {ROLE_CONST} if is_in else {ROLE_UNUSED}
        desc = {ROLE_CLOCK: "S_AXI_ACLK", ROLE_RESET_N: "S_AXI_ARESETN", ROLE_RESET: "not S_AXI_ARESETN",
                ROLE_REG: "RW" if is_in else "RO", "mem": tr("external"), ROLE_PIN: info["dir"], ROLE_CONST: "'0'",
                ROLE_UNUSED: "open"}
        for cap, keys in self.sections:
            cap.setVisible(any(k in allowed for k in keys))
        for k, rb in self.opts.items():
            rb.setVisible(k in allowed)
            rb.note = desc[k]
            rb.setChecked(k == role)
            rb.setEnabled(k != "mem" and not bool(info["block"]))
            rb.update()
        self.target_cb.clear()
        self.extra.setVisible(role in (ROLE_REG, ROLE_PIN, ROLE_CONST, ROLE_CUSTOM))
        show = {self.target_cb: False, self.target_ed: False, self.width_v: False, self.acc_v: False}
        self.placed.setText("")
        if role == ROLE_REG:
            self.extra_cap.setText(tr("Field"))
            self.target_lbl.setText(tr("Field"))
            show[self.target_cb] = show[self.width_v] = show[self.acc_v] = True
            names = self.step.field_names
            cur = info["targets"]
            if not info["block"]:
                self.target_cb.addItem(tr("unplaced"), UNPLACED_TARGET)
            if len(cur) > 1:
                self.target_cb.addItem(", ".join(names.get(x, x) for x in cur), cur)
            choices = [] if info["block"] else register_choices(self.step.ed.inst, info["key"])
            for c in sorted(set(choices) | set(cur if len(cur) == 1 else [])):
                self.target_cb.addItem(names.get(c, c), c)
            want = cur if len(cur) > 1 else (cur[0] if cur else UNPLACED_TARGET)
            self.target_cb.setCurrentIndex(next((k for k in range(self.target_cb.count())
                                                 if self.target_cb.itemData(k) == want), 0))
            self.width_v.setText(str(info["width"]))
            self.acc_v.setText("RW" if is_in else "RO")
            self.placed.setText("\n".join(self.step.placed_in(cur)) if cur else tr("unplaced"))
        elif role in (ROLE_PIN, ROLE_CONST):
            self.extra_cap.setText(ROLE_LABEL[role])
            show[self.target_ed] = True
            self.target_ed.setText(info["targets"][0] if info["targets"] else "")
        elif role == ROLE_CUSTOM:
            self.extra_cap.setText(tr("Custom"))
            self.placed.setText(", ".join(info["targets"]))
        for w_, on in show.items():
            w_.setVisible(on)
            lbl = self.form.labelForField(w_)
            if lbl is not None:
                lbl.setVisible(on)
        self.target_ed.setReadOnly(bool(info["block"]))
        self.target_cb.setEnabled(not info["block"])
        self.note.setText(tr("Wired in block {0}").format(info["block"]) if info["block"] else "")
        self.note.setVisible(bool(info["block"]))
        self._fill = False

    def _pick(self, role):
        if self._fill or self.key is None:
            return
        info = self.step._infos.get(self.key)
        if info is not None and info["role"] == role:
            self.opts[role].setChecked(True)
            return
        self.step.set_role(self.key, role)

    def _target_picked(self, k):
        if self._fill or self.key is None:
            return
        self.step.set_role(self.key, ROLE_REG, self.target_cb.itemData(k))

    def _target_typed(self):
        if self._fill or self.key is None:
            return
        role = next((k for k, rb in self.opts.items() if rb.isChecked()), None)
        if role in (ROLE_PIN, ROLE_CONST) and self.target_ed.text().strip():
            self.step.set_role(self.key, role, self.target_ed.text().strip())


class InterfaceStep(_Step):
    """Step 2: what the IP makes of the core (prototype): generics with their binding, every core as a
    schematic whose port chips say where each port goes (or the same as a table), the port groups,
    and the inspector of the selected port on the right. Parameters and the raw connection list are
    under the two sections at the bottom."""

    def __init__(self, editor):
        super().__init__(editor)
        self.lay.setContentsMargins(0, 0, 0, 0)
        outer = QHBoxLayout()
        outer.setContentsMargins(18, 16, 18, 16)
        outer.setSpacing(16)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        body = QWidget()
        self.body = QVBoxLayout(body)
        self.body.setContentsMargins(0, 0, 4, 0)
        self.body.setSpacing(12)
        scroll.setWidget(body)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll = scroll
        outer.addWidget(scroll, 1)
        self.auto_btn = QToolButton()
        self.auto_btn.setText(tr("Auto-assign"))
        self.auto_btn.setToolTip(tr("Clock and reset by name, register ports by name, the rest IP pins "
                                    "(only ports without a role)"))
        self.auto_btn.clicked.connect(self.auto)
        self.inspector = Inspector(self)
        outer.addWidget(self.inspector)
        self.lay.addLayout(outer)
        # header
        head = QHBoxLayout()
        head.setSpacing(12)
        head.addWidget(PW.heading(tr("Interface")))
        self.counts = PW.mono_label("", True, 12)
        self.counts.setMinimumWidth(40)
        self.counts.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        head.addWidget(self.counts, 1)
        self.chips = [PW.Chip() for _ in range(3)]
        for c in self.chips:
            head.addWidget(c)
        self.view = PW.Segmented([("sch", tr("Schematic")), ("tbl", tr("Table"))])
        self.view.changed.connect(lambda _k: self.refresh())
        head.addSpacing(6)
        head.addWidget(self.view)
        self.body.addLayout(head)
        # generics
        self.gen = _table([tr("Generic"), tr("Type"), tr("Default"), tr("Binding"), tr("Value")], 1)
        self.gen.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.gen.verticalHeader().setDefaultSectionSize(34)
        self.gen.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        for c in (0, 2, 4):
            self.gen.horizontalHeader().setSectionResizeMode(c, QHeaderView.ResizeMode.Fixed)
        self.gen.setColumnWidth(0, 110)
        self.gen.setColumnWidth(2, 70)
        self.gen.setColumnWidth(3, 270)
        self.gen.setColumnWidth(4, 90)
        self.gen.setShowGrid(False)
        self.body.addWidget(self.gen)
        # schematic / table
        self.schematic = PW.Schematic()
        self.schematic.picked.connect(self.select)
        self.body.addWidget(self.schematic)
        self.ports = _table([tr("Port"), tr("Direction"), tr("Width"), tr("Role"), tr("Target")], 4)
        self.ports.verticalHeader().setDefaultSectionSize(34)
        self.ports.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        self.ports.setColumnWidth(3, 200)
        self.ports.setShowGrid(False)
        self.body.addWidget(self.ports)
        self.block_box = QVBoxLayout()
        self.block_box.setSpacing(10)
        self.body.addLayout(self.block_box)
        self._block_widgets = []
        # port groups
        grow = QHBoxLayout()
        grow.setSpacing(8)
        self.groups = [_GroupCard(tr("AXI clock & reset"), [("", "axi")], "axi"),
                       _GroupCard(tr("Register map"), [(tr("Fields"), "reg"), (tr("Memory"), "mem")], "navy"),
                       _GroupCard(tr("Pins"), [("", "pin")], "pin"),
                       _GroupCard(tr("Unassigned"), [("", "none")], "none")]
        for g, span in zip(self.groups, (1, 2, 1, 1)):
            grow.addWidget(g, span)
        self.body.addLayout(grow)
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
        self.if_ed.editingFinished.connect(self._if_edited)
        self.gen.itemChanged.connect(self._gen_value_edited)
        self.ports.itemChanged.connect(self._target_edited)
        self.ports.currentCellChanged.connect(self._port_row_selected)
        self.sel = None
        self.field_names = {}
        self._infos = {}

    def _port_row_selected(self, row, *_):
        if self._filling or row < 0:
            return
        it = self.ports.item(row, 0)
        key = it.data(Qt.ItemDataRole.UserRole) if it is not None else None
        if key and key != self.sel:
            self.select(key)

    # ------------------------------------------------------------ model of the ports
    def _port_infos(self, inst):
        """{key: info} of every core port, in core order (own core & cores[] editable, blocks read-only)."""
        out = {}
        if inst is None:
            return out
        d = self.d
        block_names = {b["name"] for b in (inst.blocks or [])}
        peer = {}
        for src, dst in inst.nets:
            for a, b in ((src, dst), (dst, src)):
                if a[0] and a[0].startswith("core."):
                    peer.setdefault(a[0], []).append(b[0] if b[0] else f"const.{b[3]}")
        for label, ent, _gens in inst.cores:
            is_block = bool(label and label in block_names)
            for p in ent.ports:
                key = f"core.{label}.{p.name}" if label else f"core.{p.name}"
                if key not in inst.ends:
                    continue
                direction, w, _ = inst.ends[key]
                if is_block:
                    role, targets = peer_role(peer.get(key, []), key in inst.todo)
                else:
                    role, targets = port_role(d, key, direction, self.ed.page.spec.unplaced)
                width = w if is_block else width_expr(d, ent, p, label)
                out[key] = {"key": key, "name": p.name, "dir": "in" if direction == "dst" else "out",
                            "decl": p.type_text, "role": role, "targets": targets, "width": width,
                            "block": label if is_block else "", "w1": w == 1, "label": label}
        return out

    def _target_text(self, info):
        role, tg = info["role"], info["targets"]
        if role in ROLE_TIP:
            return ROLE_TIP[role]
        if role == ROLE_REG:
            return ", ".join(self.field_names.get(x, x) for x in tg) or tr("unplaced")
        if role == ROLE_PIN:
            return tg[0] if tg else ""
        if role == ROLE_CONST:
            return f"'{tg[0]}'" if tg else "'0'"
        if role == ROLE_UNUSED:
            return "open"
        if role == ROLE_NONE:
            return tr("unassigned")
        return ", ".join(x.replace("regs.", "") for x in tg)

    def _tag(self, info):
        role = info["role"]
        if role in ROLE_TIP:
            return "AXI"
        return {ROLE_REG: "RW" if info["dir"] == "in" else "RO", ROLE_PIN: "PIN", ROLE_CONST: "K", ROLE_UNUSED: "—",
                ROLE_NONE: "?", ROLE_CUSTOM: "…"}[role]

    def placed_in(self, targets):
        """Where the register block ports `targets` are: "REG[bits]  0xOFF" lines."""
        spec = self.ed.page.spec
        want = {t.lower() for t in targets}
        out = []
        for r in spec.registers:
            for f in r.fields:
                if f.kind in G.KINDS and {p.lower() for p in G.port_names(r, f)} & want:
                    bits = f"[{f.lsb}]" if f.width == 1 else f"[{f.lsb + f.width - 1}:{f.lsb}]"
                    out.append(f"{r.name}{bits}   0x{r.offset:02X}")
        return out

    # ------------------------------------------------------------ fill
    def refresh(self):
        inst, d = self.ed.inst, self.d
        core = inst.core if inst is not None else None
        self._filling = True
        self.field_names = field_names(self.ed.page.spec, getattr(self.ed.page, "_layout", []) or [])
        self._infos = self._port_infos(inst)
        infos = list(self._infos.values())
        n_cores = len(inst.cores) if inst is not None else 0
        if n_cores > 1 or (n_cores and core is None):
            self.counts.setText(tr("{0} cores · {1} ports").format(n_cores, len(infos)))
        elif core is not None:
            self.counts.setText(tr("{0} · {1} generics · {2} ports").format(core.name, len(core.generics), len(core.ports)))
        else:
            self.counts.setText(tr("Choose the core's VHDL file in the Source step."))
        nf = sum(1 for i in infos if i["role"] == ROLE_REG)
        npin = sum(1 for i in infos if i["role"] == ROLE_PIN)
        nopen = sum(1 for i in infos if i["role"] == ROLE_NONE)
        self.chips[0].set(tr("{0} fields").format(nf), "reg")
        self.chips[1].set(tr("{0} pins").format(npin), "pin")
        self.chips[2].set(tr("{0} unassigned").format(nopen), "none" if nopen else "dim")
        self.gen.setVisible(core is not None and bool(core.generics))
        self._fill_generics(core)
        sch = self.view.value == "sch"
        self.schematic.setVisible(sch and bool(infos))
        block_names = {b["name"] for b in (inst.blocks if inst else ())}
        has_user_cores = core is not None or any(lb and lb not in block_names for lb, _e, _g in (inst.cores if inst else ()))
        self.ports.setVisible(not sch and has_user_cores)
        if sch:
            self._fill_schematic(inst)
            self._fill_blocks(None)
        else:
            self._fill_ports(inst, core)
            self._fill_blocks(inst)
        regs_mode = inst is not None and inst.mode == "regs"
        self.groups[3].title.setText((tr("Wired in HDL") if regs_mode else tr("Unassigned")).upper())
        self.groups[3].kind = "dim" if regs_mode else "none"
        by = lambda roles: [i["name"] if not i["label"] else f"{i['label']}.{i['name']}"   # noqa: E731
                            for i in infos if i["role"] in roles]
        self.groups[0].set([by((ROLE_CLOCK, ROLE_RESET_N, ROLE_RESET))])
        self.groups[1].set([by((ROLE_REG,)), []])
        self.groups[2].set([by((ROLE_PIN, ROLE_CONST, ROLE_UNUSED, ROLE_CUSTOM))])
        self.groups[3].set([by((ROLE_NONE,))])
        self.if_ed.setText(str((d.get("core") or {}).get("if", "")))
        for t in (self.params, self.derived, self.checks, self.conns, self.pins):
            t.fill(d)
            _fit(t.table, 10)
        self.param_sec.summary.setText(tr("{0} parameters · {1} derived · {2} checks").format(
            len(d.get("parameters", []) or []), len(d.get("derived", []) or []), len(d.get("checks", []) or [])))
        self.adv_sec.summary.setText(tr("{0} connections · {1} pins").format(
            len(d.get("connect", []) or []), len(d.get("pins", []) or [])))
        self.delegate.ends = inst.ends if inst is not None else {}
        self.auto_btn.setEnabled(bool(suggestions(d, inst)))
        if self.sel not in self._infos:
            self.sel = next((k for k, i in self._infos.items() if i["role"] == ROLE_NONE and not i["label"]),
                            next(iter(self._infos), None))
        self.schematic.select(self.sel)
        self.inspector.show_port(self._infos.get(self.sel))
        self._filling = False

    def _fill_schematic(self, inst):
        cores = []
        layout = {b["name"]: b for b in inst.blocks}
        gens = (self.d.get("core") or {}).get("generics") or {}
        for label, ent, _g in inst.cores:
            rows = {"in": [], "out": []}
            for i in self._infos.values():
                if i["label"] != label:
                    continue
                rows[i["dir"]].append({"key": i["key"], "name": i["name"], "tag": self._tag(i), "to": self._target_text(i),
                                       "kind": ROLE_KIND[i["role"]], "wide": not i["w1"],
                                       "wtag": "" if i["w1"] else f"[{i['width']}]"})
            if label in layout:
                b = layout.get(label, {})
                note = tr("block {0} · {1}").format(label, block_source_label(b))
                gen = ""
            elif label:
                cdict = next((c for c in (self.d.get("cores") or []) if c.get("name") == label), {})
                cgens = cdict.get("generics") or {}
                note = ", ".join(os.path.basename(s) for s in (cdict.get("sources") or ()))
                gen = " ".join(f"{g.name}={cgens.get(g.name, g.default)}" for g in ent.generics)
            else:
                note = tr("local registers") if inst.blocks else ""
                gen = " ".join(f"{g.name}={gens.get(g.name, g.default)}" for g in ent.generics)
            cores.append({"inst": f"u_{label}" if label else "u_core", "note": note, "ent": ent.name, "gen": gen,
                          "ins": rows["in"], "outs": rows["out"]})
        self.schematic.set_data(cores, self.sel)

    def _fill_generics(self, core):
        self.gen.setRowCount(0)
        for g in (core.generics if core is not None else []):
            r = self.gen.rowCount()
            self.gen.insertRow(r)
            rng = "" if g.range_low is None or g.kind == "std_logic_vector" else f" range {g.range_low} to {g.range_high}"
            name = _cell(g.name, False)
            name.setFont(theme.mono_font())
            self.gen.setItem(r, 0, name)
            typ = _cell(g.type_text.split(" range")[0] + rng, False)
            typ.setFont(theme.mono_font())
            typ.setForeground(QColor(theme.manager().tokens["muted"]))
            self.gen.setItem(r, 1, typ)
            dflt = _cell(str(g.default), False)
            dflt.setFont(theme.mono_font())
            self.gen.setItem(r, 2, dflt)
            use = generic_use(self.d, g)
            seg = PW.Segmented(GENERIC_USES, small=True)
            seg.set_value(use)
            seg.changed.connect(lambda k, g=g: self._use_changed(g, k))
            cell = QWidget()
            cl = QHBoxLayout(cell)
            cl.setContentsMargins(6, 3, 6, 3)
            cl.addWidget(seg)
            cl.addStretch(1)
            self.gen.setCellWidget(r, 3, cell)
            val = (self.d.get("core") or {}).get("generics", {}).get(g.name)
            shown = str(g.default) if use == "default" else str(val)
            it = _cell(shown, use == "value")
            it.setFont(theme.mono_font())
            if use != "value":
                it.setForeground(QColor(theme.manager().tokens["muted"]))
            self.gen.setItem(r, 4, it)
        _fit(self.gen)

    def _fill_ports(self, inst, core):
        self.ports.setRowCount(0)
        t = theme.manager().tokens
        block_names = {b["name"] for b in (inst.blocks if inst is not None else ())}
        user_cores = [(lb, ent) for lb, ent, _g in (inst.cores if inst is not None else ())
                      if not lb or lb not in block_names]
        for label, ent in user_cores:
            for p in ent.ports:
                key = f"core.{label}.{p.name}" if label else f"core.{p.name}"
                if key not in inst.ends:
                    continue
                direction, w, _ = inst.ends[key]
                role, targets = port_role(self.d, key, direction, self.ed.page.spec.unplaced)
                r = self.ports.rowCount()
                self.ports.insertRow(r)
                disp_name = f"{label}.{p.name}" if label else p.name
                self.ports.setItem(r, 0, _cell(disp_name, False))
                self.ports.setItem(r, 1, _cell(p.direction, False))
                self.ports.setItem(r, 2, _cell(width_expr(self.d, ent, p, label), False))
                cb = QComboBox()
                opts = ([ROLE_CLOCK, ROLE_RESET_N, ROLE_RESET] if direction == "dst" and w == 1 else [])
                opts += [ROLE_REG, ROLE_PIN] + ([ROLE_CONST] if direction == "dst" else [ROLE_UNUSED])
                if role not in opts:
                    opts.insert(0, role)
                for k in opts:
                    cb.addItem(ROLE_LABEL[k], k)
                cb.setCurrentIndex(opts.index(role))
                cb.currentIndexChanged.connect(lambda _i, key=key, cb=cb: self._role_changed(key, cb.currentData()))
                self.ports.setCellWidget(r, 3, cb)
                if role == ROLE_REG:
                    tc = QComboBox()
                    tc.addItem(tr("unplaced"), UNPLACED_TARGET)
                    choices = register_choices(inst, key)
                    if len(targets) > 1:
                        tc.addItem(", ".join(targets), targets)
                    for c in sorted(set(choices) | set(targets if len(targets) == 1 else [])):
                        tc.addItem(self.field_names.get(c, c), c)
                    want = targets if len(targets) > 1 else (targets[0] if targets else UNPLACED_TARGET)
                    cur = next((k for k in range(tc.count()) if tc.itemData(k) == want), 0)
                    tc.setCurrentIndex(cur)
                    tc.currentIndexChanged.connect(lambda _i, key=key, tc=tc: self._role_changed(key, ROLE_REG,
                                                                                             tc.currentData()))
                    self.ports.setCellWidget(r, 4, tc)
                    self.ports.setItem(r, 4, _cell("", False))
                else:
                    text = ROLE_TIP.get(role) or ", ".join(targets)
                    it = _cell(text, role in (ROLE_PIN, ROLE_CONST))
                    if role == ROLE_NONE:
                        it.setText(tr("unassigned"))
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
        t = theme.manager().tokens
        for label, ent, _gens in inst.cores:
            if not label or label not in layout:
                continue
            b = layout[label]
            box = QWidget()
            bl = QVBoxLayout(box)
            bl.setContentsMargins(0, 6, 0, 0)
            bl.setSpacing(4)
            head = QHBoxLayout()
            head.addWidget(PW.mono_label(f"u_{label}  ·  {ent.name}", False, 12))
            head.addWidget(PW.mono_label(tr("block {0} · {1}").format(label, block_source_label(b)), True, 11), 1)
            bl.addLayout(head)
            tab = _table([tr("Port"), tr("Direction"), tr("Width"), tr("Connection")], 3)
            tab.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
            tab.setShowGrid(False)
            for i in self._infos.values():
                if i["label"] != label:
                    continue
                r = tab.rowCount()
                tab.insertRow(r)
                tab.setItem(r, 0, _cell(i["name"], False))
                tab.setItem(r, 1, _cell(i["dir"], False))
                tab.setItem(r, 2, _cell(str(i["width"]), False))
                it = _cell(self._target_text(i), False)
                if i["role"] == ROLE_NONE:
                    it.setForeground(QColor(t["muted"] if inst.mode == "regs" else t["warn_t"]))
                tab.setItem(r, 3, it)
            _fit(tab, 40)
            bl.addWidget(tab)
            self.block_box.addWidget(box)
            self._block_widgets.append(box)

    # ------------------------------------------------------------ edits
    def select(self, key):
        self.sel = key
        self.schematic.select(key)
        self.inspector.show_port(self._infos.get(key))

    def set_role(self, key, role, target=None):
        info = self._infos.get(key)
        if info is None or info["block"]:
            return
        self._role_changed(key, role, target)

    def next_open(self):
        keys = [k for k, i in self._infos.items() if i["role"] == ROLE_NONE and not i["block"]]
        if not keys:
            return
        after = [k for k in keys if list(self._infos).index(k) > list(self._infos).index(self.sel)] \
            if self.sel in self._infos else keys
        self.select((after or keys)[0])

    def open_advanced(self):
        self.adv_sec.open()
        self.scroll.ensureWidgetVisible(self.adv_sec)

    def _role_changed(self, key, role, target=None):
        if self._filling:
            return
        unp_changed = set_port_role(self.d, self.ed.inst, key, role, target)
        if unp_changed:
            self.ed.page.sync_unplaced_from_template()
        self.sel = key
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
        if self._filling or item.column() != 4:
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

    def auto(self):
        if apply_suggestions(self.d, self.ed.inst):
            self.changed.emit()


def problem_rows(inst, layout=()):
    """Review rows [(tag, object, text)] of a built instance (prototype: ERROR, WARN, INFO, OK)."""
    def split(msg):
        m = re.match(r"^'([^']+)'\s*(.*)$", msg)
        if m:
            return m.group(1), m.group(2).lstrip(": ")
        head, sep, tail = msg.partition(": ")
        if sep and len(head) <= 40:
            return head, tail
        return inst.name, msg
    rows = [("ERROR",) + split(m) for m in inst.errors]
    todo = [w_ for w_ in inst.warnings if inst.mode == "regs" and ("TODO" in w_ or "not used" in w_)]
    rows += [("WARN",) + split(m) for m in inst.warnings if m not in todo]
    for b in layout:
        lbl = block_source_label(b)
        if b.get("detached"):
            rows.append(("WARN", b["name"], tr("detached from {0}: its driver may no longer match").format(lbl)))
        else:
            rows.append(("INFO", b["name"], tr("block from {0} at 0x{1:04X} · offsets kept").format(
                lbl, b["base"])))
    if todo:
        rows.append(("INFO", tr("{0} ports").format(len(todo)),
                     tr("not in the register map · TODO signals in {0} skeleton").format(inst.top_name)))
    if inst.ok:
        files = f"{inst.name}_regs.vhd, {inst.top_name}.vhd ({tr('skeleton')})" if inst.mode == "regs" \
            else f"{inst.name}.vhd, {inst.name}_regs.vhd"
        rows.insert(0, ("OK", inst.name, f"{files} · VHDL-93"))
    return rows


class CheckStep(_Step):
    """Step 4 (Review): the IP's figures, the problem list, the generated files; the values the check
    builds the IP for and Save IP at the bottom."""

    def __init__(self, editor):
        super().__init__(editor)
        self.lay.setContentsMargins(18, 16, 18, 16)
        self.lay.setSpacing(12)
        head = QHBoxLayout()
        head.setSpacing(10)
        head.addWidget(PW.heading(tr("Review")))
        self.sub = PW.mono_label("", True, 12)
        head.addWidget(self.sub)
        head.addStretch(1)
        self.lay.addLayout(head)
        trow, self.tiles = PW.tile_row([tr("Registers"), tr("Fields"), tr("Blocks"), tr("Address space"), tr("Errors")])
        self.lay.addLayout(trow)
        self.problems = PW.ProblemList()
        self.prob_scroll = QScrollArea()
        self.prob_scroll.setWidgetResizable(True)
        self.prob_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.prob_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.prob_scroll.setFixedHeight(self.problems.ROW + 4)
        self.prob_scroll.setWidget(self.problems)
        self.lay.addWidget(self.prob_scroll)
        fbox = PW.Box(0, 0)
        self.files = PW.TabStrip()
        fbox.lay.addWidget(self.files)
        self.text = QPlainTextEdit()
        self.text.setReadOnly(True)
        self.text.setFrameShape(QFrame.Shape.NoFrame)
        self.text.setFont(theme.mono_font())
        self.text.setProperty("mono", "true")
        self.text.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        fbox.lay.addWidget(self.text, 1)
        self.lay.addWidget(fbox, 1)
        # the check's values and Save IP
        row = QHBoxLayout()
        row.setSpacing(10)
        p_scroll = QScrollArea()
        p_scroll.setWidgetResizable(True)
        p_scroll.setFrameShape(QFrame.Shape.NoFrame)
        p_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        p_scroll.setFixedHeight(36)
        p_host = QWidget()
        self.form = QHBoxLayout(p_host)
        self.form.setContentsMargins(0, 0, 0, 0)
        self.form.setSpacing(10)
        p_scroll.setWidget(p_host)
        row.addWidget(p_scroll, 1)
        row.addWidget(ui.label(tr("Instance"), "muted"))
        self.inst_ed = QLineEdit("ip0")
        self.inst_ed.setFont(theme.mono_font())
        self.inst_ed.setProperty("mono", "true")
        self.inst_ed.setFixedWidth(120)
        self.inst_ed.setToolTip(tr("Instance name used for the check (the generated entity names)"))
        row.addWidget(self.inst_ed)
        self.save_btn = ui.button(tr("Save IP"), None, "primary", lambda *_: self.ed.page.save(),
                                  tr("Write the IP definition (register map, parameters, core, pins, connections)"))
        row.addWidget(self.save_btn)
        self.lay.addLayout(row)
        self._edits = {}
        self._texts = []
        self.regs_txt = self.top_txt = None
        self.files.changed.connect(self._show_tab)
        self.inst_ed.editingFinished.connect(self._values_changed)

    def refresh(self):
        try:
            params = T.parameters(self.d)
        except SpecError:
            params = []
        if [p["name"] for p in params] != list(self._edits):
            while self.form.count():
                w_ = self.form.takeAt(0).widget()
                if w_ is not None:
                    w_.deleteLater()
            self._edits = {}
            for p in params:
                self.form.addWidget(PW.mono_label(p["name"], True, 11))
                e = QLineEdit(str(self.ed.preview.get(p["name"], p["default"])))
                e.setFont(theme.mono_font())
                e.setProperty("mono", "true")
                e.setFixedWidth(90)
                e.setToolTip(f"{p['desc'] or p['name']}  ({p['min']} .. {p['max']})")
                e.editingFinished.connect(self._values_changed)
                self.form.addWidget(e)
                self._edits[p["name"]] = e
        inst = self.ed.inst
        if inst is None:
            return
        page = self.ed.page
        spec = page.spec
        layout = getattr(page, "_layout", []) or []
        nreg = len(spec.registers) if spec is not None else 0
        nf = sum(len(r.fields) for r in spec.registers) if spec is not None else 0
        span = max([spec.span if spec is not None else 0] + [b["base"] + b["size"] for b in layout])
        self.sub.setText(tr("register block {0}_regs").format(inst.name) if inst.mode == "regs"
                         else tr("instance {0}").format(inst.name))
        vals = (nreg, nf, len(layout), f"0x{span - 1:03X}" if span else "—", len(inst.errors))
        for k, v in zip(self.tiles, vals):
            self.tiles[k].set(v)
        rows = problem_rows(inst, layout)
        self.problems.set_rows(rows)
        self.prob_scroll.setFixedHeight(min(160, max(1, len(rows)) * self.problems.ROW + 4))
        if inst.mode == "regs":         # register block first, then the skeleton
            files = [(f"{inst.name}_regs.vhd", inst.regs_vhdl),
                     (tr("{0}.vhd (skeleton)").format(inst.top_name), inst.top_vhdl)]
        else:
            files = [(f"{inst.name}.vhd", inst.top_vhdl), (f"{inst.name}_regs.vhd", inst.regs_vhdl)]
        self._texts = files
        self.files.set_tabs([n for n, _ in files])
        self._show_tab(self.files.current)

    def _show_tab(self, k):
        if 0 <= k < len(self._texts):
            self.text.setPlainText(self._texts[k][1])

    def file_text(self, name_part):
        """The generated text of the file whose tab names `name_part` ("" when none)."""
        return next((t for n, t in self._texts if name_part in n), "")

    def _values_changed(self):
        vals = {}
        for k, e in self._edits.items():
            vals[k] = e.text().strip()
        self.ed.preview = vals
        self.ed.inst_name = self.inst_ed.text().strip() or "ip0"
        if hasattr(self.ed.page, "_refresh_param_bar"):
            self.ed.page._refresh_param_bar()
        self.changed.emit()


# ============================================================================ the step list
class IpSteps(QWidget):
    """Step rail + step pages around the Register Map Editor's register page."""

    def __init__(self, page, regs_page):
        super().__init__()
        self.page = page
        self.template = None        # the IP definition (register map template dict) or None: plain map
        self.base_dir = ""
        self.preview = {}
        self.inst_name = "ip0"
        self.inst = None
        self.states = ["todo"] * len(STEP_NAMES)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.steps = PW.StepRail(tr("IP definition"))
        self.steps.set_steps([(n, "", "todo") for n in STEP_NAMES])
        self.stack = QStackedWidget()
        self.source_step, self.iface_step, self.check_step = SourceStep(self), InterfaceStep(self), CheckStep(self)
        for w_ in (self.source_step, self.iface_step, regs_page, self.check_step):
            self.stack.addWidget(w_)
        for s in (self.source_step, self.iface_step, self.check_step):
            s.changed.connect(self._changed)
        lay.addWidget(self.steps)
        lay.addWidget(self.stack, 1)
        self.steps.picked.connect(self.go)
        self.set_template(None)

    # ------------------------------------------------------------ state
    def set_template(self, d, base_dir=""):
        """Show an IP definition (or 0-core plain map dict) inside the unified 4-step editor."""
        self.template = d
        self.base_dir = base_dir
        card = getattr(self.page, "ipcard", None)
        if card is not None and d is not None:
            self.source_step.ip_slot.addWidget(card)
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
        core = d.get("core")
        extra = d.get("cores") or []
        if (core is None and not extra) or d.get("blocks"):
            self.go(STEP_REGS)
        elif (core or {}).get("sources"):
            self.go(STEP_IFACE)
        else:
            self.go(STEP_SOURCE)

    def rebuild(self):
        """Build the instance for the preview values and refresh the marks and the open step."""
        if self.template is None:
            return
        d = self.template
        self.inst = inst = W.build(d, self.preview, self.inst_name, self.base_dir, language())
        probs = step_problems(inst)
        core = d.get("core")
        extra = d.get("cores") or []
        new_ip = core is not None and not core.get("sources") and not extra and not d.get("registers") and not d.get("blocks")
        regs_mode = inst.mode == "regs"
        warn = [w_ for w_ in inst.warnings if not regs_mode or not ("TODO" in w_ or "not used" in w_)]
        spec = self.page.spec
        unplaced = len(spec.unplaced) if spec is not None else 0
        unplaced_cores = {_strip_slice(_unplaced_core_port(u)).lower()
                          for u in (spec.unplaced if spec is not None else []) if _unplaced_core_port(u)}
        open_cores = {_strip_slice(o).lower() for o in (d.get("open") or [])}

        def _msg_core(msg):
            m = re.match(r"^'([^']+)'", msg)
            return m.group(1).lower() if m else ""

        if_probs = [m for m in probs[STEP_IFACE] if _msg_core(m) not in unplaced_cores]
        if_warn = [w_ for w_ in warn if _msg_core(w_) not in (unplaced_cores | open_cores)]
        open_ports = sum(1 for k in inst.ends if k.startswith("core.") and k in inst.todo) if regs_mode else 0
        n_ports = sum(1 for k in inst.ends if k.startswith("core."))
        errs = len(inst.errors)
        if inst.core is not None:
            src_sub = f"{inst.core.name} +{len(extra)}" if extra else inst.core.name
        elif extra:
            src_sub = tr("{0} cores").format(len(extra))
        elif core is None:
            src_sub = tr("no core")
        else:
            src_sub = ""
        if regs_mode and open_ports:
            if_sub = tr("{0} in HDL").format(open_ports)
        elif if_probs or if_warn:
            if_sub = tr("{0} unassigned").format(len(if_probs) + len(if_warn))
        else:
            if_sub = tr("{0}/{0} ports").format(n_ports) if n_ports else ""
        nreg = len(spec.registers) if spec is not None else 0
        regs_sub = tr("{0} unplaced").format(unplaced) if unplaced else tr("{0} reg").format(nreg)
        chk_sub = (tr("{0} error") if errs == 1 else tr("{0} errors")).format(errs) if errs else tr("ready")
        states = []
        for k in range(len(STEP_NAMES)):
            bad = (bool(if_probs) or bool(if_warn)) if k == STEP_IFACE else (
                bool(probs[k]) or (k == STEP_CHECK and errs) or (k == STEP_REGS and unplaced))
            states.append("todo" if k == STEP_SOURCE else "off") if new_ip else states.append("warn" if bad else "ok")
        self.states = states
        subs = ([src_sub, if_sub, regs_sub, chk_sub] if not new_ip else ["", "", "", ""])
        step_msgs = [probs[STEP_SOURCE], if_probs, probs[STEP_REGS], probs[STEP_CHECK]]
        tips = [("\n".join(step_msgs[k]) if step_msgs[k] else tr("No problems")) if not new_ip
                else (tr("Choose the core's VHDL file first") if k else "") for k in range(len(STEP_NAMES))]
        self.steps.set_steps([(STEP_NAMES[k], subs[k], states[k]) for k in range(len(STEP_NAMES))], tips)
        w_ = self.stack.currentWidget()
        if isinstance(w_, _Step):
            w_.refresh()

    def go(self, step):
        self.steps.set_current(step)
        self.stack.setCurrentIndex(step)
        w_ = self.stack.currentWidget()
        if isinstance(w_, _Step):
            w_.refresh()

    def _changed(self):
        self.page.template_changed()

    def core_chosen(self):
        """A core file / entity was chosen: build, give the ports their roles when none has one yet,
        and go on to the Interface step."""
        self.page.template_changed()
        if self.inst is not None and self.inst.core is not None and not (
                (self.template.get("connect") or []) or (self.template.get("unplaced") or [])
                or (self.template.get("open") or [])):
            if apply_suggestions(self.template, self.inst):
                self.page.template_changed()
        self.go(STEP_IFACE if self.inst is not None and self.inst.core is not None else STEP_SOURCE)
