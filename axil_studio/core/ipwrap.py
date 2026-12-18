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

Composite IP (owner decision 2026-12-17): one AXI slave and one register map over several cores.

    "blocks": [ {"name": "crc", "src": "../crc/crc_regs.regspec.json", "base": "0x1000",
                 "detached": false, "registers": [...]} ... ]
        another IP's saved register map, placed at `base` (default: the next free address aligned to
        the block's size, a power of two of at least 0x100; this IP's own registers come first, at 0).
        Its registers are renamed <NAME>_<REG> (ports o_<name>_<reg>_<field>), its core becomes
        instance u_<name> (endpoints core.<name>.<port>), its pins pin.<name>_<pin>, and its own
        connections come along. "detached": true uses the block's "registers" given here instead of
        the file's (the driver of the original IP may then not match).
    field "mirror": "<BLOCK>.<REG>.<FIELD>" (or "<REG>.<FIELD>")
        a read-only copy of another field: its input is wired to whatever drives that field.
    "generate": "wrapper" | "regs"
        wrapper (default): the generated AXI wrapper <inst> holds the register block and the cores;
        every port must be connected. regs: only the register block is generated, plus a top skeleton
        "top" (default <inst>_top) that the designer completes and owns (Studio writes it once): it
        holds the register block and the cores with every register map signal wired; ports left
        unconnected (the data path between the cores) are TODO signals.

Rules checked (the result lists every problem): each core input, register block input and output pin is
driven, every bit exactly once; directions and widths match; every name exists; a constant fits its width.
Unused outputs of the core or of the register block are reported as warnings.
"""

import copy
import json
import os
import re

from . import axilgen_vhdl as GV
from . import regtemplate as T
from . import sources as SRC
from . import vhdlparse as VP
from .axilgen import SpecError
from axil_studio.i18n import tr

IP_KEYS = ("derived", "checks", "core", "pins", "connect", "blocks", "generate", "top")   # also in regtemplate.TEMPLATE_KEYS
GENERATE_MODES = ("wrapper", "regs")


def is_ip_definition(d):
    """True when register spec dict `d` is an IP definition or parameterized template."""
    return isinstance(d, dict) and (T.is_template(d) or any(k in d for k in IP_KEYS))
MIN_BLOCK = 0x100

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
        self.core = None            # vhdlparse.Entity or None (the IP's own core)
        self.core_generics = {}     # {generic: value}
        self.core_sources = []      # absolute paths
        self.cores = []             # [(label, Entity, generics)]: label "" is the own core, else a block
        self.blocks = []            # [{name, base, size, src}] of a composite IP
        self.mode = "wrapper"       # GENERATE_MODES
        self.top_name = name        # entity of top_vhdl: <name> (wrapper) or the skeleton's name
        self.todo = []              # endpoints left for the designer (regs mode)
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
    if values:
        clean = {}
        for k, v in values.items():
            if isinstance(v, str) and ("'" in v or v.strip().lower() in ("true", "false")):
                try:
                    clean[k] = VP.parse_verilog_value(v)[0]
                    continue
                except VP.VhdlValueError:
                    pass
            clean[k] = v
        values = clean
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
    inst.mode = str(d.get("generate", "wrapper") or "wrapper")
    if inst.mode not in GENERATE_MODES:
        inst.errors.append(tr("generate must be one of {0}").format(", ".join(GENERATE_MODES)))
        return inst
    inst.top_name = str(d.get("top") or f"{name}_top") if inst.mode == "regs" else name
    if d.get("blocks") or _has_mirror(d):
        try:
            d = compose(d, names, base_dir, inst)
        except SpecError as e:
            inst.errors.append(str(e))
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
    for c in d.get("cores", []) or []:
        if "if" in c and not T.evaluate(c["if"], names, f"cores.{c.get('name', '?')}.if"):
            continue
        _core(inst, c, names, base_dir, ends, c["name"])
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

    nets = inst.nets = _connect(inst, d, names, ends, todo=inst.mode == "regs")
    if not inst.errors:
        inst.top_vhdl = _top(inst, regs, ends, nets)
    return inst


# ============================================================================ composite IP
def _has_mirror(d):
    return any(f.get("mirror") for r in d.get("registers", []) or [] for f in r.get("fields", []) or [])


def _span(regs):
    """Bytes a plain register list takes from address 0."""
    end = 0
    for r in regs:
        off = r.get("offset", 0)
        off = off if isinstance(off, int) else int(str(off), 0)
        n = int(r.get("mementries", 0) or 0)
        size = 4 * n if n else max(4, int(r.get("regwidth", 32)) // 8)
        end = max(end, off + size)
    return end


def _block_size(span):
    size = MIN_BLOCK
    while size < span:
        size *= 2
    return size


_PORT = re.compile(r"^([io])_(.+)$", re.I)


def _block_end(text, blk, env=None):
    """An endpoint of block `blk`'s own connections, renamed for the composite IP."""
    m = _END.match(str(text))
    if not m:
        raise SpecError(tr("block {0}: '{1}' is not an endpoint").format(blk, text))
    kind, nm, sl = m.group(1), m.group(2), m.group(3)
    if sl is not None and env is not None:
        sl = ":".join(str(T.evaluate(part, env, f"block {blk}")) for part in sl.split(":"))
    tail = f"[{sl}]" if sl is not None else ""
    if kind == "regs":
        pm = _PORT.match(nm)
        if pm and nm.lower() != "o_irq":
            nm = f"{pm.group(1)}_{blk}_{pm.group(2)}"
    elif kind == "core":
        nm = f"{blk}_{nm}" if "." in nm else f"{blk}.{nm}"
    elif kind == "pin":
        nm = f"{blk}_{nm}"
    return f"{kind}.{nm}{tail}"


def load_block(b, base_dir, libraries=None):
    """(path_or_empty, template dict) of the register map a block entry points at.

    Resolution order:
      1. Embedded/detached inline definition (`detached` + `def` dict)
      2. IP Library reference (`library` + `ip` [+ optional `version`])
      3. File reference (`src`: relative, absolute, or @studio/...)
      4. Inline `def` dict
    """
    if b.get("detached") and isinstance(b.get("def"), dict):
        return "", copy.deepcopy(b["def"])
    if b.get("library") and b.get("ip"):
        from . import axilgen as G
        from .library import IPLibrary
        lib_path = SRC.resolve(str(b["library"]), base_dir)
        lib = None
        if libraries is not None:
            norm = os.path.normcase(os.path.abspath(lib_path))
            if isinstance(libraries, dict):
                lib = libraries.get(norm) or libraries.get(lib_path)
            else:
                lib = next((x for x in libraries if getattr(x, "path", None)
                            and os.path.normcase(os.path.abspath(x.path)) == norm), None)
        if lib is None:
            if not os.path.isfile(lib_path):
                raise SpecError(tr("Block '{0}': IP library not found: {1}").format(b.get("name", "?"), lib_path))
            try:
                lib = IPLibrary.load(lib_path, verify=False)
            except (OSError, ValueError) as e:
                raise SpecError(tr("Block '{0}': {1}").format(b.get("name", "?"), e)) from None
        ver = str(b.get("version") or "").strip() or None
        entry = lib.get(str(b["ip"]), ver)
        if entry is None:
            raise SpecError(tr("Block '{0}': IP '{1}' not found in library {2}").format(
                b.get("name", "?"), b.get("ip"), lib_path))
        bd = copy.deepcopy(entry.regspec) if isinstance(entry.regspec, dict) else G.spec_from_ipblock(entry.ip).to_dict()
        return lib_path, bd
    if b.get("src"):
        path = SRC.resolve(str(b["src"]), base_dir)
        if not os.path.isfile(path):
            raise SpecError(tr("Block '{0}': register map not found: {1}").format(b.get("name", "?"), path))
        try:
            with open(path, encoding="utf-8") as f:
                return path, json.load(f)
        except (OSError, ValueError) as e:
            raise SpecError(tr("Block '{0}': {1}").format(b.get("name", "?"), e)) from None
    if isinstance(b.get("def"), dict):
        return "", copy.deepcopy(b["def"])
    raise SpecError(tr("Block '{0}': missing source (library, src or def)").format(b.get("name", "?")))


def compose(d, names, base_dir="", inst=None):
    """The flat definition of a composite IP: this IP's registers at 0, each block's registers at its
    base (renamed), the blocks' cores / pins / connections renamed and appended, mirrors wired.
    Parameters and expressions of this IP are resolved with `names`; a block is elaborated with its
    own defaults (or its "values", which may reference parent parameters)."""
    plain, _ = T.elaborate_dict(d, {k: v for k, v in names.items() if k in {p["name"] for p in T.parameters(d)}},
                                extra={k: v for k, v in names.items() if k not in {p["name"] for p in T.parameters(d)}})
    out = {k: v for k, v in d.items() if k not in ("parameters", "registers", "blocks")}
    out["connect"] = list(d.get("connect", []) or [])
    out["pins"] = list(d.get("pins", []) or [])
    user_cores = []
    for c in d.get("cores") or []:
        if "if" in c and not T.evaluate(c["if"], names, f"cores.{c.get('name', '?')}.if"):
            continue
        user_cores.append({
            "name": str(c.get("name", "")),
            "entity": str(c.get("entity", "")),
            "sources": [SRC.resolve(s_, base_dir) for s_ in c.get("sources", [])],
            "generics": {
                g: (e if isinstance(e, int) else T.evaluate(e, names, f"cores.{c.get('name', '?')}.generics.{g}"))
                for g, e in (c.get("generics") or {}).items()
            },
        })
    out["cores"] = user_cores
    regs = [dict(r, fields=[dict(f) for f in r.get("fields", [])]) for r in plain["registers"]]
    top = _block_size(_span(regs)) if d.get("blocks") else 0
    seen = set()
    layout = []
    for k, b in enumerate(d.get("blocks", []) or []):
        bn = str(b.get("name", ""))
        if not T._NAME.match(bn) or bn.lower() in seen:
            raise SpecError(tr("blocks[{0}]: name '{1}' is not valid or used twice").format(k, bn))
        seen.add(bn.lower())
        path, bd = load_block(b, base_dir)
        bdir = os.path.dirname(path) if path else base_dir
        bvals = {}
        for vk, vv in (b.get("values") or {}).items():
            if isinstance(vv, str) and "'" not in vv and vv.strip().lower() not in ("true", "false"):
                bvals[vk] = T.evaluate(vv, names, f"block {bn} values.{vk}")
            else:
                bvals[vk] = vv
        bnames, failed = resolve(bd, bvals)
        for expr, msg in failed:
            raise SpecError(tr("Block '{0}': {1}").format(bn, message(msg) or expr))
        src = dict(bd, registers=b["registers"]) if b.get("detached") and b.get("registers") is not None else bd
        if src.get("blocks") or _has_mirror(src):
            src = compose(src, bnames, bdir)
            bplain = src
        else:
            bparams = {p["name"] for p in T.parameters(src)}
            bplain, _ = T.elaborate_dict(src, {x: v for x, v in bnames.items() if x in bparams},
                                         extra={x: v for x, v in bnames.items() if x not in bparams})
        size = _block_size(_span(bplain["registers"]))
        if b.get("base") not in (None, "", "auto"):
            base = b["base"] if isinstance(b["base"], int) else int(str(b["base"]), 0)
            if base % size:
                raise SpecError(tr("Block '{0}': base 0x{1:X} is not a multiple of its size 0x{2:X}").format(bn, base, size))
        else:
            base = (top + size - 1) // size * size
        top = max(top, base + size)
        layout.append({"name": bn, "base": base, "size": size, "src": path,
                       "library": str(b.get("library", "")), "ip": str(b.get("ip", "")),
                       "version": str(b.get("version", "")),
                       "embedded": bool(not path and isinstance(b.get("def"), dict)),
                       "detached": bool(b.get("detached")),
                       "values": dict(b.get("values") or {}),
                       "template": T.is_template(bd), "entity": (bd.get("core") or {}).get("entity", ""),
                       "regs": [bn.upper() + "_" + r["name"] for r in bplain["registers"]]})
        P = bn.upper() + "_"
        for r in bplain["registers"]:
            r = dict(r, name=P + r["name"], offset=base + int(str(r.get("offset", 0)), 0),
                     fields=[dict(f) for f in r.get("fields", [])])
            for key in ("alias", "wbuffer_trigger", "rbuffer_trigger"):
                if isinstance(r.get(key), str) and r[key]:
                    r[key] = P + r[key]
            regs.append(r)
        c = src.get("core") or {}
        if c and ("if" not in c or T.evaluate(c["if"], bnames, f"block {bn} core.if")):
            out["cores"].append({"name": bn, "entity": c.get("entity", ""),
                                 "sources": [SRC.resolve(s_, bdir) for s_ in c.get("sources", [])],
                                 "generics": {g: (e if isinstance(e, int) else T.evaluate(e, bnames, f"block {bn} core.generics.{g}"))
                                              for g, e in (c.get("generics") or {}).items()}})
        for sc in src.get("cores") or []:
            if "if" in sc and not T.evaluate(sc["if"], bnames, f"block {bn} cores.if"):
                continue
            out["cores"].append({"name": f"{bn}_{sc.get('name', '')}", "entity": sc.get("entity", ""),
                                 "sources": [SRC.resolve(s_, bdir) for s_ in sc.get("sources", [])],
                                 "generics": {g: (e if isinstance(e, int) else T.evaluate(e, bnames, f"block {bn} cores.generics.{g}"))
                                              for g, e in (sc.get("generics") or {}).items()}})
        for j, p in enumerate(src.get("pins", []) or []):
            w = f"block {bn} pins[{j}]"
            if "if" in p and not T.evaluate(p["if"], bnames, w + ".if"):
                continue
            out["pins"].append(dict({x: v for x, v in p.items() if x != "if"}, name=f"{bn}_{p.get('name', '')}",
                                    width=T.evaluate(p.get("width", 1), bnames, w + ".width")))
        for j, cn in enumerate(src.get("connect", []) or []):
            w = f"block {bn} connect[{j}]"
            if "if" in cn and not T.evaluate(cn["if"], bnames, w + ".if"):
                continue
            n = T.evaluate(cn["count"], bnames, w + ".count") if "count" in cn else None
            for i in range(n) if n is not None else [None]:
                env = dict(bnames, i=i) if i is not None else bnames
                dsts = cn.get("to", [])
                dsts = [dsts] if isinstance(dsts, str) else dsts
                fr = str(cn.get("from", ""))
                fr = fr if fr.startswith("const.") else _block_end(T.substitute(fr, env, w), bn, env)
                if fr.startswith("const."):
                    fr = "const." + str(T.evaluate(fr[6:], env, w))
                out["connect"].append({"from": fr, "to": [_block_end(T.substitute(t, env, w), bn, env) for t in dsts]})
    # mirrors: a read-only copy wired to the source of the mirrored field
    byname = {r["name"].upper(): r for r in regs}
    for r in regs:
        for f in r["fields"]:
            ref = f.pop("mirror", None)
            if not ref:
                continue
            parts = str(ref).split(".")
            if len(parts) == 3:
                tr_, tf = (parts[0] + "_" + parts[1]).upper(), parts[2]
            elif len(parts) == 2:
                tr_, tf = parts[0].upper(), parts[1]
            else:
                raise SpecError(tr("{0}.{1}: mirror '{2}' must be BLOCK.REG.FIELD or REG.FIELD").format(r["name"], f.get("name"), ref))
            tgt = byname.get(tr_)
            tfield = next((x for x in (tgt or {}).get("fields", []) if str(x.get("name", "")).upper() == tf.upper()), None)
            if tfield is None:
                raise SpecError(tr("{0}.{1}: mirrored field '{2}' not found").format(r["name"], f.get("name"), ref))
            f["kind"] = "RO"
            f["width"] = tfield.get("width", 1)
            want = f"regs.i_{tgt['name']}_{tfield['name']}".lower()
            mine = f"regs.i_{r['name']}_{f['name']}".lower()
            for cn in out["connect"]:          # not connected yet: the build reports the copy's input
                dsts = cn.get("to", [])
                dsts = [dsts] if isinstance(dsts, str) else list(dsts)
                if any(str(t).strip().lower() == want for t in dsts):
                    cn["to"] = dsts + [mine]
                    break
    out["registers"] = regs
    if inst is not None:
        inst.blocks = layout
    return out


def _core_only(inst, d, names, base_dir):
    """The register map cannot be built (e.g. a new IP without registers yet): still read the core, so
    its generics and ports can be shown and given roles."""
    core = d.get("core") or {}
    inst.ends = {}
    try:
        if core and ("if" not in core or T.evaluate(core["if"], names, "core.if")):
            _core(inst, core, names, base_dir, inst.ends)
        for c in d.get("cores", []) or []:
            if "if" not in c or T.evaluate(c["if"], names, f"cores.{c.get('name', '?')}.if"):
                _core(inst, c, names, base_dir, inst.ends, c.get("name", ""))
    except SpecError as e:
        inst.errors.append(str(e))
    return inst


def _core(inst, core, names, base_dir, ends, label=""):
    ent_name = str(core.get("entity", ""))
    srcs = [SRC.resolve(s, base_dir) for s in core.get("sources", [])]
    if label:
        inst.core_sources = inst.core_sources + [s for s in srcs if s not in inst.core_sources]
    else:
        inst.core_sources = srcs + [s for s in inst.core_sources if s not in srcs]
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
    if not label:
        inst.core = entity
    gens = {}
    for g, expr in (core.get("generics") or {}).items():
        if entity.generic(g) is None:
            inst.errors.append(tr("Core '{0}' has no generic '{1}'").format(entity.name, g))
            continue
        gens[entity.generic(g).name] = expr if isinstance(expr, int) else T.evaluate(expr, names, f"core.generics.{g}")
    try:
        VP.generic_map_entries(entity, gens)
    except VP.VhdlValueError as e:
        inst.errors.append(str(e))
        return
    if not label:
        inst.core_generics = gens
    inst.cores.append((label, entity, gens))
    pre = f"core.{label}." if label else "core."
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
        ends[f"{pre}{p.name}"] = ("src" if p.direction == "out" else "dst", w, s)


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


def _connect(inst, d, names, ends, todo=False):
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
            if missing and todo:
                inst.todo.append(key)
                inst.warnings.append(tr("'{0}' is not connected: TODO in the top skeleton").format(key))
            elif missing:
                inst.errors.append(tr("'{0}' is not driven (bits {1})").format(key, _ranges(missing)))
        elif not key.startswith("bus.") and key not in used and not key.startswith("pin."):
            if todo:
                inst.todo.append(key)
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
    return f"{kind}_{nm}".replace(".", "_")


def _label(label):
    return f"u_{label}" if label else "u_core"


def _skeleton_names(inst, regs, ends, nets):
    """Readable signal names for the top skeleton: a core port's signal is <core>_<port without i_/o_>
    (the own core: the IP name), a register block output feeding one core input whole takes that
    input's name; names that clash with a port of the top get a "_s" suffix."""
    own = re.sub(r"_core$", "", inst.core.name) if inst.core is not None else "core"
    taken = {p.name.lower() for p in regs.ports if p.name.upper().startswith("S_AXI_")}
    taken |= {pn.lower() for pn, *_ in inst.pins}

    def core_name(key):
        parts = key.split(".")
        lab, port = (parts[1], parts[2]) if len(parts) == 3 else (own, parts[1])
        base = _PORT.sub(lambda m: m.group(2), port)
        if base.lower() == lab.lower():
            base = "out" if ends[key][0] == "src" else "in"
        return f"{lab}_{base}"

    alias = {}
    for src, dst in nets:
        if src[0] and src[0].startswith("regs.") and dst[0].startswith("core."):
            if (src[1], src[2]) == (0, ends[src[0]][1] - 1) and (dst[1], dst[2]) == (0, ends[dst[0]][1] - 1):
                alias.setdefault(src[0], core_name(dst[0]))
    names, used = {}, set(taken)
    for key in ends:
        if key.startswith(("pin.", "bus.")):
            continue
        base = alias.get(key) or (core_name(key) if key.startswith("core.") else key.split(".", 1)[1])
        nm = base
        while nm.lower() in used:
            nm += "_s"
        used.add(nm.lower())
        names[key] = nm

    def sig(key):
        return names.get(key) or _sig(key)
    return sig


def _top(inst, regs, ends, nets):
    n = inst.name
    skel = inst.mode == "regs"
    t = inst.top_name
    sig = _skeleton_names(inst, regs, ends, nets) if skel else _sig
    if skel:
        head = ["-" * 80,
                f"-- Entity      : {t}",
                "-- Standard    : VHDL-93",
                "-- Generated   : top skeleton by AXIL Studio, written once; this file is yours.",
                f"-- Contents    : u_regs ({n}_regs, the AXI4-Lite register block)"
                + "".join(f", {_label(lb)} ({e.name})" for lb, e, _ in inst.cores),
                "--               Every register map signal is connected. Signals marked TODO are the",
                "--               data path between the cores: connect them here or in HDL Designer.",
                "-- Reset       : S_AXI_ARESETN is the asynchronous active-low reset from a reset bridge",
                "--               (docs/RESET_STANDARD.md, RST-01).",
                "-" * 80, ""]
    else:
        head = ["-" * 80,
                f"-- Entity      : {n}",
                "-- Standard    : VHDL-93",
                "-- Generated   : by AXIL Studio (HDL Generator) from the IP definition; do not edit.",
                f"-- Purpose     : AXI wrapper of IP instance {n}: the register block {n}_regs (generated from",
                "--               the register map) and the IP core" + ("s" if len(inst.cores) > 1 else "")
                + ", joined by wires only.",
                "-- Reset       : S_AXI_ARESETN is the asynchronous active-low reset from a reset bridge",
                "--               (docs/RESET_STANDARD.md, RST-01); this entity has no registers.",
                "-" * 80, ""]
    L = head + [
         "library ieee;", "use ieee.std_logic_1164.all;", "",
         f"entity {t} is",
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
    L += ["    );", f"end entity {t};", "", f"architecture {'struct' if skel else 'rtl'} of {t} is", ""]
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
            direct[dkey] = sig(src[0])
    nets_all = nets
    nets = [(s_, d_) for s_, d_ in nets if d_[0] not in direct]
    internal = [(k, v) for k, v in ends.items() if k.startswith(("regs.", "core.")) and k not in direct]
    derived = sorted({s_[0] for s_, _ in nets_all if s_[0] and s_[0].startswith("bus.") and s_[0][4:] in BUS_DERIVED})
    internal += [(k, ends[k]) for k in derived]
    if internal:
        ws = max(len(sig(k)) for k, _ in internal)
        todo = [x for x in internal if x[0] in inst.todo]
        for k, (_, w, s) in [x for x in internal if x[0] not in inst.todo]:
            L.append(f"    signal {sig(k):<{ws}} : {_vtype(w, s)};")
        if todo:
            L += ["", "    -- TODO data path: drive / use these signals"]
            for k, (_, w, s) in todo:
                L.append(f"    signal {sig(k):<{ws}} : {_vtype(w, s)};")
        L.append("")
    L += ["begin", "", f"    u_regs : entity work.{n}_regs",
          "        generic map (",
          "            C_AXI_ADDR_WIDTH => C_AXI_ADDR_WIDTH,",
          "            OPT_SKIDBUFFER   => OPT_SKIDBUFFER,",
          "            OPT_LOWPOWER     => OPT_LOWPOWER",
          "        )", "        port map ("]
    L += _portmap([(p.name, p.name if p.name.upper().startswith("S_AXI_")
                    else direct.get(f"regs.{p.name}", sig(f"regs.{p.name}"))) for p in regs.ports])
    L.append("        );")
    for label, ent, gens in inst.cores:
        pre = f"core.{label}." if label else "core."
        L += ["", f"    {_label(label)} : entity work.{ent.name}"]
        gm = VP.generic_map_entries(ent, gens)
        if gm:
            wg = max(len(g) for g, _ in gm)
            L.append("        generic map (")
            L += [f"            {g:<{wg}} => {lit}{',' if k < len(gm) - 1 else ''}" for k, (g, lit) in enumerate(gm)]
            L.append("        )")
        L.append("        port map (")
        L += _portmap([(p.name, direct.get(pre + p.name, sig(pre + p.name))) for p in ent.ports])
        L.append("        );")
    L += ["", "    -- connections"]
    for k in derived:
        L.append(f"    {sig(k)} <= {BUS_DERIVED[k[4:]]};")
    for src, dst in nets:
        dkey, dlo, dhi = dst[0], dst[1], dst[2]
        _, dw, ds = ends[dkey]
        lhs = _sel(sig(dkey), ds, dlo, dhi) if (dlo, dhi) != (0, dw - 1) else sig(dkey)
        width = dhi - dlo + 1
        if src[3] is not None:
            one_bit = ds or (dlo == dhi and lhs != sig(dkey))
            rhs = f"'{src[3]}'" if one_bit else '"' + format(src[3], f"0{width}b") + '"'
        else:
            skey = src[0]
            _, sw, ss = ends[skey]
            rhs = _sel(sig(skey), ss, src[1], src[2]) if (src[1], src[2]) != (0, sw - 1) else sig(skey)
            # one bit: std_logic <-> std_logic_vector(0 downto 0)
            if width == 1:
                if ds and not ss and rhs == sig(skey):
                    rhs = f"{rhs}(0)"
                if ss and not ds and lhs == sig(dkey):
                    lhs = f"{lhs}(0)"
        L.append(f"    {lhs} <= {rhs};")
    L += ["", f"end architecture {'struct' if skel else 'rtl'};", ""]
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


# ============================================================================ unified IP helpers
def elaborate_spec(d, values=None, base_dir="", module=None):
    """Elaborate an IPDefinition dict `d` for `values` into `(ModuleSpec, resolved_names, layout)`."""
    names, failed = resolve(d, values)
    for expr, msg in failed:
        raise SpecError(message(msg) or tr("Check failed: {0}").format(expr))
    layout = []
    src = d
    if d.get("blocks") or _has_mirror(d):
        class _Hold:
            blocks = []
        hold = _Hold()
        src = compose(d, names, base_dir, hold)
        layout = hold.blocks
    params = {p["name"] for p in T.parameters(src)}
    spec, _ = T.elaborate(src, {k: v for k, v in names.items() if k in params},
                          module or d.get("module") or "ip",
                          extra={k: v for k, v in names.items() if k not in params})
    return spec, names, layout


def to_ipblock(d, base_dir="", name=None, source=""):
    """Convert an IPDefinition dict `d` into `model.IPBlock`, keeping the full definition in `regspec`."""
    from . import axilgen as G
    from .model import IPBlock
    regspec = copy.deepcopy(d)
    ip_name = str(name or regspec.get("module") or "ip")
    regspec["module"] = ip_name
    try:
        spec, _names, _layout = elaborate_spec(regspec, {}, base_dir, module=ip_name)
        ip = G.to_ipblock(spec, 0, with_spec=False)
    except (SpecError, TypeError, KeyError, AttributeError, ValueError, OverflowError):
        plain_regs = []
        try:
            plain = G.ModuleSpec.from_dict({
                "format": regspec.get("format", G.SPEC_FORMAT),
                "version": regspec.get("version", 1),
                "module": ip_name,
                "desc": str(regspec.get("desc", "")),
                "packed": bool(regspec.get("packed", True)),
                "panel": str(regspec.get("panel", "")),
                "ip_version": str(regspec.get("ip_version", "")),
                "registers": [r for r in (regspec.get("registers") or [])
                              if isinstance(r, dict)
                              and (isinstance(r.get("offset", 0), int)
                                   or (isinstance(r.get("offset"), str) and T._is_number(r["offset"])))],
            })
            plain_regs = G.to_ipblock(plain, 0, with_spec=False).registers
        except Exception:  # noqa: BLE001 - draft IP definition may have unelaborated formula fields
            plain_regs = []
        ip = IPBlock(ip_name, 0, str(regspec.get("desc", "")), plain_regs,
                     version=str(regspec.get("ip_version", "")),
                     panel=str(regspec.get("panel", "")))
    ip.name = ip_name
    ip.regspec = regspec
    if source:
        ip.source = source
    if regspec.get("ip_version"):
        ip.version = str(regspec["ip_version"])
    if regspec.get("panel"):
        ip.panel = str(regspec["panel"])
    return ip


def block_from_entry(name, lib, entry, base_dir="", base=None, values=None, embed=False):
    """Create a composite `blocks[]` entry from an `IPLibrary` and `LibEntry`."""
    from . import axilgen as G
    lib_path = getattr(lib, "path", None)
    lib_dir = os.path.dirname(os.path.abspath(lib_path)) if lib_path else ""
    out = {"name": str(name)}
    if base not in (None, "", "auto"):
        out["base"] = base
    if values:
        out["values"] = dict(values)
    if embed or not lib_path:
        raw = entry.regspec if isinstance(entry.regspec, dict) else G.spec_from_ipblock(entry.ip).to_dict()
        out["detached"] = True
        out["def"] = SRC.rebase_regspec(raw, lib_dir, base_dir)
    else:
        out["library"] = SRC.relative(os.path.abspath(lib_path), base_dir) if base_dir else os.path.abspath(lib_path)
        out["ip"] = entry.name
        if entry.version:
            out["version"] = entry.version
    return out
