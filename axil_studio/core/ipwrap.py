"""The AXI wrapper of an IP instance: the generated register block and the IP's core, joined by wires.

Owner decision (2026-12-17, D13): an IP is a core (VHDL, written by hand) plus a register map; AXIL Studio
generates, per IP instance, the register block (axilgen_vhdl) and a top that holds the register block and
the core and only wires them (no logic). The user sees the two as one "AXI wrapper". Everything is set in
the IP's definition, with no Python: parameters, derived values and checks, the core and its generics, the
IP's pins and the connections.

The definition lives in the register map template (regtemplate.py) beside "parameters" and "registers":

    "derived": [ {"name": "HAS_IN", "expr": "NIN > 0", "desc": ""} ... ]      values computed from others
    "checks":  [ {"expr": "DEFAULT_OUTPUT >> NOUT == 0", "msg": {"en": "...", "tr": "..."}} ... ]
    "core": {"entity": "axilgpio_core", "sources": ["axilgpio_core.vhd"], "if": "NIN > 0",
             "generics": {"NIN": "NIN"}}
    "pins": [ {"name": "o_gpio", "dir": "out", "width": "NOUT", "if": "...", "desc": ""} ... ]
    "connect": [ {"from": "core.o_pins", "to": ["regs.i_indata_pins", "regs.i_changed_tgl"], "if": "..."} ... ]

Endpoints of a connection:
    regs.<port>    a port of the generated register block (o_<reg>_<field>, i_<reg>_<field>, o_irq ...)
    core.<port>    a port of the core entity
    pin.<name>     a pin of the IP
    bus.aclk / bus.aresetn   the AXI clock and the asynchronous active-low reset (from a reset bridge)
    bus.areset               the same reset active high (not S_AXI_ARESETN), for a core that wants it
    const.<expr>   a constant (from only)
    any of them may end with a bit slice: [msb:lsb] or [bit] (expressions allowed)
A connection with "count": "N" is repeated for i = 0 .. N-1, "{i}" in its endpoints being the index.

Rules checked (the result lists every problem): each core input, register block input and output pin is
driven, every bit exactly once; directions and widths match; every name exists; a constant fits its width.
Unused outputs of the core or of the register block are reported as warnings.
"""

import os
import re

from . import axilgen_vhdl as GV
from . import regtemplate as T
from . import vhdlparse as VP
from .axilgen import SpecError
from axil_studio.i18n import tr

IP_KEYS = ("derived", "checks", "core", "pins", "connect")     # also in regtemplate.TEMPLATE_KEYS

BUS_PORTS = {"aclk": "S_AXI_ACLK", "aresetn": "S_AXI_ARESETN"}
BUS_DERIVED = {"areset": "not S_AXI_ARESETN"}     # bus sources made in the wrapper
TOP_GENERICS = (("C_AXI_ADDR_WIDTH", "positive", None), ("OPT_SKIDBUFFER", "boolean", "false"),
                ("OPT_LOWPOWER", "boolean", "false"))
_END = re.compile(r"^\s*(regs|core|pin|bus|const)\.(.+?)\s*(?:\[([^\[\]]+)\])?\s*$")
_SLV = re.compile(r"^std_logic_vector\s*\(\s*(-?\d+)\s+(downto|to)\s+(-?\d+)\s*\)$", re.I)


class Instance:
    """One elaborated IP instance: what the HDL Generator writes and the problems found."""

    def __init__(self, name):
        self.name = name
        self.values = {}            # parameters and derived values
        self.spec = None            # register block ModuleSpec
        self.regs_vhdl = ""         # <name>_regs.vhd
        self.top_vhdl = ""          # <name>.vhd (the AXI wrapper)
        self.core = None            # vhdlparse.Entity or None
        self.core_generics = {}     # {generic: value}
        self.core_sources = []      # absolute paths
        self.pins = []              # [(name, dir, width)]
        self.errors = []
        self.warnings = []
        self.ends = {}              # endpoint -> (src | dst, width, scalar), as far as elaboration got
        self.nets = []              # checked connections [(src, dst)]

    @property
    def ok(self):
        return not self.errors


# ============================================================================ values
def resolve(d, values=None):
    """(names, check failures): parameters and derived values; failures are [(expr, msg)]."""
    names = T.resolve_values(d, values)
    for k, dv in enumerate(d.get("derived", []) or []):
        name = str(dv.get("name", ""))
        if not T._NAME.match(name) or name in names or name == "i":
            raise SpecError(tr("derived[{0}]: name '{1}' is not valid or used twice").format(k, name))
        names[name] = T.evaluate(dv.get("expr", ""), names, f"derived {name}")
    failed = []
    for k, c in enumerate(d.get("checks", []) or []):
        if not T.evaluate(c.get("expr", ""), names, f"checks[{k}]"):
            failed.append((c.get("expr", ""), c.get("msg", "")))
    return names, failed


def message(msg, lang="en"):
    """The text of a check message ({"en": .., "tr": ..} or a plain string)."""
    if isinstance(msg, dict):
        return msg.get(lang) or msg.get("en") or next(iter(msg.values()), "")
    return str(msg)


# ============================================================================ ports
def port_shape(type_text, env, where):
    """(width, scalar) of a std_logic / std_logic_vector port; vector bounds may use the generics in env."""
    t = VP._resolve_port_type(type_text, env).strip()
    if t.lower() in ("std_logic", "std_ulogic"):
        return 1, True
    m = _SLV.match(t)
    if not m:
        raise SpecError(tr("{0}: only std_logic and std_logic_vector ports can be connected, not {1}")
                        .format(where, type_text))
    a, b = int(m.group(1)), int(m.group(3))
    if (m.group(2).lower() == "downto" and a < b) or (m.group(2).lower() == "to" and a > b):
        raise SpecError(tr("{0}: empty vector {1}").format(where, t))
    if m.group(2).lower() == "to" or min(a, b) != 0:
        raise SpecError(tr("{0}: vector ports must be (N-1 downto 0), not {1}").format(where, t))
    return a + 1, False


def _vtype(width, scalar):
    return "std_logic" if scalar else f"std_logic_vector({width - 1} downto 0)"


def _sel(sig, scalar, lo, hi):
    """VHDL for bits hi..lo of a signal (all of it when it is the whole signal)."""
    if scalar:
        return sig
    if lo == hi:
        return f"{sig}({lo})"
    return f"{sig}({hi} downto {lo})"


# ============================================================================ elaboration
def build(d, values=None, name="ip0", base_dir="", lang="en"):
    """Instance `name` of IP definition `d` (a register map template with the IP keys) for the
    settings `values`. base_dir: the folder the core sources are relative to."""
    inst = Instance(name)
    try:
        names, failed = resolve(d, values)
    except SpecError as e:
        inst.errors.append(str(e))
        return inst
    inst.values = names
    for expr, msg in failed:
        inst.errors.append(message(msg, lang) or tr("Check failed: {0}").format(expr))
    if inst.errors:
        return inst
    try:
        params = {p["name"] for p in T.parameters(d)}
        spec, _ = T.elaborate(d, {k: v for k, v in names.items() if k in params}, f"{name}_regs",
                              extra={k: v for k, v in names.items() if k not in params})
    except SpecError as e:
        inst.errors.append(str(e))
        return _core_only(inst, d, names, base_dir)
    inst.spec = spec
    try:
        inst.regs_vhdl = GV.gen_vhdl(spec)
        regs = VP.parse_entity(inst.regs_vhdl)
    except Exception as e:      # noqa: BLE001 (any generator failure is a problem of this instance)
        inst.errors.append(tr("Register block: {0}").format(e))
        return _core_only(inst, d, names, base_dir)

    ends = {}                   # "regs.x" -> (dir from the wrapper's view: "src" | "dst", width, scalar)
    for p in regs.ports:
        if p.name.upper().startswith("S_AXI_"):
            continue
        w, s = port_shape(p.type_text, {}, f"{name}_regs.{p.name}")
        ends[f"regs.{p.name}"] = ("src" if p.direction == "out" else "dst", w, s)
    inst.ends = ends

    core = d.get("core") or {}
    if core and ("if" not in core or T.evaluate(core["if"], names, "core.if")):
        _core(inst, core, names, base_dir, ends)
    if inst.errors:
        return inst

    for k, p in enumerate(d.get("pins", []) or []):
        where = f"pins[{k}] ({p.get('name', '?')})"
        if "if" in p and not T.evaluate(p["if"], names, where + ".if"):
            continue
        pname = str(p.get("name", ""))
        if not T._NAME.match(pname) or pname.upper().startswith("S_AXI_") or any(x[0] == pname for x in inst.pins):
            inst.errors.append(tr("{0}: pin name is not valid or used twice").format(where))
            continue
        if p.get("dir") not in ("in", "out"):
            inst.errors.append(tr("{0}: dir must be in or out").format(where))
            continue
        w = T.evaluate(p.get("width", 1), names, where + ".width")
        if w < 1:
            inst.errors.append(tr("{0}: width must be at least 1").format(where))
            continue
        scalar = bool(p.get("scalar", w == 1))
        inst.pins.append((pname, p["dir"], w, scalar))
        ends[f"pin.{pname}"] = ("src" if p["dir"] == "in" else "dst", w, scalar)
    for b in list(BUS_PORTS) + list(BUS_DERIVED):
        ends[f"bus.{b}"] = ("src", 1, True)

    nets = inst.nets = _connect(inst, d, names, ends)
    if not inst.errors:
        inst.top_vhdl = _top(inst, regs, ends, nets)
    return inst


def _core_only(inst, d, names, base_dir):
    """The register map cannot be built (e.g. a new IP without registers yet): still read the core, so
    its generics and ports can be shown and given roles."""
    core = d.get("core") or {}
    inst.ends = {}
    try:
        if core and ("if" not in core or T.evaluate(core["if"], names, "core.if")):
            _core(inst, core, names, base_dir, inst.ends)
    except SpecError as e:
        inst.errors.append(str(e))
    return inst


def _core(inst, core, names, base_dir, ends):
    ent_name = str(core.get("entity", ""))
    srcs = [os.path.normpath(os.path.join(base_dir, s)) for s in core.get("sources", [])]
    inst.core_sources = srcs
    entity = None
    for s in srcs:
        if not os.path.isfile(s):
            inst.errors.append(tr("Core source not found: {0}").format(s))
            return
        try:
            found = [e for e in VP.parse_entities(open(s, encoding="utf-8").read())
                     if e.name.lower() == ent_name.lower()]
        except VP.VhdlParseError as e:
            inst.errors.append(f"{os.path.basename(s)}: {e}")
            return
        entity = entity or (found[0] if found else None)
    if entity is None:
        inst.errors.append(tr("Entity '{0}' not found in the core sources").format(ent_name))
        return
    inst.core = entity
    gens = {}
    for g, expr in (core.get("generics") or {}).items():
        if entity.generic(g) is None:
            inst.errors.append(tr("Core '{0}' has no generic '{1}'").format(entity.name, g))
            continue
        gens[entity.generic(g).name] = T.evaluate(expr, names, f"core.generics.{g}")
    try:
        VP.generic_map_entries(entity, gens)
    except VP.VhdlValueError as e:
        inst.errors.append(str(e))
        return
    inst.core_generics = gens
    env = VP._numeric_generic_env(entity, gens)
    for p in entity.ports:
        if p.direction not in ("in", "out"):
            inst.errors.append(tr("Core port {0}: only in / out ports are supported").format(p.name))
            continue
        try:
            w, s = port_shape(p.type_text, env, f"{entity.name}.{p.name}")
        except SpecError as e:
            inst.errors.append(str(e))
            continue
        ends[f"core.{p.name}"] = ("src" if p.direction == "out" else "dst", w, s)


def _endpoint(text, names, ends, where, role):
    """(key, lo, hi, const) of one endpoint; const is (value) for const.<expr>."""
    m = _END.match(str(text))
    if not m:
        raise SpecError(tr("{0}: '{1}' is not an endpoint (regs. / core. / pin. / bus. / const.)").format(where, text))
    kind, nm, sl = m.group(1), T.substitute(m.group(2), names, where), m.group(3)
    if kind == "const":
        if role != "src":
            raise SpecError(tr("{0}: a constant can only drive").format(where))
        return None, None, None, T.evaluate(nm, names, where)
    key = next((k for k in ends if k.lower() == f"{kind}.{nm}".lower()), None)
    if key is None:
        raise SpecError(tr("{0}: '{1}' does not exist in this configuration").format(where, f"{kind}.{nm}"))
    d, w, _ = ends[key]
    if d != role:
        raise SpecError(tr("{0}: '{1}' cannot be a {2}").format(
            where, key, tr("source") if role == "src" else tr("destination")))
    if sl is None:
        return key, 0, w - 1, None
    parts = [T.evaluate(x, names, where) for x in sl.split(":")]
    hi, lo = (parts[0], parts[0]) if len(parts) == 1 else (parts[0], parts[1])
    if not 0 <= lo <= hi < w:
        raise SpecError(tr("{0}: bits [{1}:{2}] are outside '{3}' ({4} bits)").format(where, hi, lo, key, w))
    return key, lo, hi, None


def _connect(inst, d, names, ends):
    """[(src(key, lo, hi, const), dst(key, lo, hi))] after checking widths and single drivers."""
    nets, driven, used = [], {}, set()
    for k, c in enumerate(d.get("connect", []) or []):
        where = f"connect[{k}]"
        if "if" in c and not T.evaluate(c["if"], names, where + ".if"):
            continue
        n = T.evaluate(c["count"], names, where + ".count") if "count" in c else None
        for i in range(n) if n is not None else [None]:
            env = dict(names, i=i) if i is not None else names
            w2 = where if i is None else f"{where}[i={i}]"
            dsts = c.get("to", [])
            dsts = [dsts] if isinstance(dsts, str) else dsts
            try:
                src = _endpoint(c.get("from", ""), env, ends, w2 + ".from", "src")
                if not dsts:
                    raise SpecError(tr("{0}: no destination").format(w2))
                for t in dsts:
                    dst = _endpoint(t, env, ends, w2 + ".to", "dst")
                    dw = dst[2] - dst[1] + 1
                    if src[3] is None:
                        sw = src[2] - src[1] + 1
                        if sw != dw:
                            raise SpecError(tr("{0}: {1} bits drive {2} bits ({3} -> {4})").format(
                                w2, sw, dw, c.get("from"), t))
                        used.add(src[0])
                    elif not 0 <= src[3] < (1 << dw):
                        raise SpecError(tr("{0}: constant {1} does not fit {2} bits").format(w2, src[3], dw))
                    for b in range(dst[1], dst[2] + 1):
                        if (dst[0], b) in driven:
                            raise SpecError(tr("{0}: bit {1} of '{2}' is already driven by {3}").format(
                                w2, b, dst[0], driven[(dst[0], b)]))
                        driven[(dst[0], b)] = w2
                    nets.append((src, dst))
            except SpecError as e:
                inst.errors.append(str(e))
    for key, (dr, w, _) in ends.items():
        if dr == "dst":
            missing = [b for b in range(w) if (key, b) not in driven]
            if missing:
                inst.errors.append(tr("'{0}' is not driven (bits {1})").format(key, _ranges(missing)))
        elif not key.startswith("bus.") and key not in used and not key.startswith("pin."):
            inst.warnings.append(tr("'{0}' is not used").format(key))
        elif key.startswith("pin.") and key not in used:
            inst.warnings.append(tr("Input pin '{0}' is not used").format(key[4:]))
    return nets


def _ranges(bits):
    out, start = [], None
    for k, b in enumerate(bits):
        if start is None:
            start = b
        if k + 1 == len(bits) or bits[k + 1] != b + 1:
            out.append(str(b) if b == start else f"{b}:{start}")
            start = None
    return ", ".join(reversed(out))


# ============================================================================ VHDL
def _sig(key):
    kind, nm = key.split(".", 1)
    if kind == "pin":
        return nm
    if kind == "bus":
        return BUS_PORTS.get(nm, f"bus_{nm}")
    return f"{kind}_{nm}"


def _top(inst, regs, ends, nets):
    n = inst.name
    L = ["-" * 80,
         f"-- Entity      : {n}",
         "-- Standard    : VHDL-93",
         "-- Generated   : by AXIL Studio (HDL Generator) from the IP definition; do not edit.",
         f"-- Purpose     : AXI wrapper of IP instance {n}: the register block {n}_regs (generated from",
         "--               the register map) and the IP core, joined by wires only.",
         "-- Reset       : S_AXI_ARESETN is the asynchronous active-low reset from a reset bridge",
         "--               (docs/RESET_STANDARD.md, RST-01); this entity has no registers.",
         "-" * 80, "",
         "library ieee;", "use ieee.std_logic_1164.all;", "",
         f"entity {n} is",
         "    generic (",
         "        C_AXI_ADDR_WIDTH : positive := " + str(_addr_default(regs)) + ";",
         "        OPT_SKIDBUFFER   : boolean  := false;",
         "        OPT_LOWPOWER     : boolean  := false",
         "    );",
         "    port ("]
    ports = []
    for p in regs.ports:
        if p.name.upper().startswith("S_AXI_"):
            ports.append((p.name, p.direction, p.type_text))
    for pname, dr, w, s in inst.pins:
        ports.append((pname, dr, _vtype(w, s)))
    wn = max(len(p[0]) for p in ports)
    for k, (pn, dr, tt) in enumerate(ports):
        L.append(f"        {pn:<{wn}} : {dr:<3} {tt}{';' if k < len(ports) - 1 else ''}")
    L += ["    );", f"end entity {n};", "", f"architecture rtl of {n} is", ""]
    # an input port of the register block / core driven whole by one source of the same shape is
    # mapped to that source directly: no signal, and no delta-cycle delay on clocks in simulation
    per_dst = {}
    for src, dst in nets:
        per_dst.setdefault(dst[0], []).append((src, dst))
    direct = {}
    for dkey, lst in per_dst.items():
        (src, dst), = lst if len(lst) == 1 else [(None, None)]
        if src is None or src[3] is not None or not dkey.startswith(("regs.", "core.")):
            continue
        _, dw, ds = ends[dkey]
        _, sw, ss = ends[src[0]]
        if (dst[1], dst[2]) == (0, dw - 1) and (src[1], src[2]) == (0, sw - 1) and ds == ss:
            direct[dkey] = _sig(src[0])
    nets_all = nets
    nets = [(s_, d_) for s_, d_ in nets if d_[0] not in direct]
    internal = [(k, v) for k, v in ends.items() if k.startswith(("regs.", "core.")) and k not in direct]
    derived = sorted({s_[0] for s_, _ in nets_all if s_[0] and s_[0].startswith("bus.") and s_[0][4:] in BUS_DERIVED})
    internal += [(k, ends[k]) for k in derived]
    if internal:
        ws = max(len(_sig(k)) for k, _ in internal)
        for k, (_, w, s) in internal:
            L.append(f"    signal {_sig(k):<{ws}} : {_vtype(w, s)};")
        L.append("")
    L += ["begin", "", f"    u_regs : entity work.{n}_regs",
          "        generic map (",
          "            C_AXI_ADDR_WIDTH => C_AXI_ADDR_WIDTH,",
          "            OPT_SKIDBUFFER   => OPT_SKIDBUFFER,",
          "            OPT_LOWPOWER     => OPT_LOWPOWER",
          "        )", "        port map ("]
    L += _portmap([(p.name, p.name if p.name.upper().startswith("S_AXI_")
                    else direct.get(f"regs.{p.name}", _sig(f"regs.{p.name}"))) for p in regs.ports])
    L.append("        );")
    if inst.core is not None:
        L += ["", f"    u_core : entity work.{inst.core.name}"]
        gm = VP.generic_map_entries(inst.core, inst.core_generics)
        if gm:
            wg = max(len(g) for g, _ in gm)
            L.append("        generic map (")
            L += [f"            {g:<{wg}} => {lit}{',' if k < len(gm) - 1 else ''}" for k, (g, lit) in enumerate(gm)]
            L.append("        )")
        L.append("        port map (")
        L += _portmap([(p.name, direct.get(f"core.{p.name}", _sig(f"core.{p.name}"))) for p in inst.core.ports])
        L.append("        );")
    L += ["", "    -- connections"]
    for k in derived:
        L.append(f"    {_sig(k)} <= {BUS_DERIVED[k[4:]]};")
    for src, dst in nets:
        dkey, dlo, dhi = dst[0], dst[1], dst[2]
        _, dw, ds = ends[dkey]
        lhs = _sel(_sig(dkey), ds, dlo, dhi) if (dlo, dhi) != (0, dw - 1) else _sig(dkey)
        width = dhi - dlo + 1
        if src[3] is not None:
            one_bit = ds or (dlo == dhi and lhs != _sig(dkey))
            rhs = f"'{src[3]}'" if one_bit else '"' + format(src[3], f"0{width}b") + '"'
        else:
            skey = src[0]
            _, sw, ss = ends[skey]
            rhs = _sel(_sig(skey), ss, src[1], src[2]) if (src[1], src[2]) != (0, sw - 1) else _sig(skey)
            # one bit: std_logic <-> std_logic_vector(0 downto 0)
            if width == 1:
                if ds and not ss and rhs == _sig(skey):
                    rhs = f"{rhs}(0)"
                if ss and not ds and lhs == _sig(dkey):
                    lhs = f"{lhs}(0)"
        L.append(f"    {lhs} <= {rhs};")
    L += ["", f"end architecture rtl;", ""]
    return "\n".join(L)


def _portmap(pairs):
    w = max(len(a) for a, _ in pairs)
    return [f"            {a:<{w}} => {b}{',' if k < len(pairs) - 1 else ''}" for k, (a, b) in enumerate(pairs)]


def _addr_default(regs):
    g = regs.generic("C_AXI_ADDR_WIDTH")
    try:
        return int(g.default)
    except (TypeError, ValueError, AttributeError):
        return 32
