"""Project address map: where each IP instance (and external slave) sits on the bus.

The address map is a tree of model.IPInstance entries. The top list is the top interconnect's
slave ports in order (SLAVE0, SLAVE1 …). A subsystem (inst.bridge) is one slave of its bus that
groups the entries behind it (inst.children, in port order, any depth); its window starts with
`self_window` bytes of its own, the rest is forwarded unchanged to its contents.

Every bus (the top one and each subsystem) gets a crossbar only when it needs one (has_xbar):
more than one slave or more than one master, unless its connection mode says "xbar" (always a
crossbar). With one master and one slave the master port connects straight to that slave and no
crossbar is generated.

Addresses are global: every bus decodes the whole address and a subsystem forwards it
unchanged, so its contents always lie inside its window.

An entry is either automatic (consecutive, window-aligned, in list order: from the start
address on the main bus, after the subsystem's own window inside a subsystem) or fixed (base
typed by hand). A subsystem's window grows with its contents unless its size was chosen by hand
(then contents that do not fit are an error). The same IP definition can be placed any number of
times. The System Builder edits the tree and the connection of every bus, the HDL Generator writes
the crossbars, the Debug Bridge reads registers through them.
"""

from . import xbargen as X
from .model import IPInstance, hex32, parse_int
from axil_studio.i18n import tr

MIN_WINDOW = 0x1000          # default slave window: 4 KB, larger when the IP needs it (changeable per project)
DEFAULT_START = 0x00000000
BRIDGE_STEM = "SUB"          # subsystem names: SUB_0, SUB_1 …
BRIDGE_LABEL = tr("Subsystem")


def need_window(span, min_window=MIN_WINDOW):
    """Smallest power-of-two window (at least min_window) holding `span` bytes."""
    w = max(4, min_window)
    while w < span:
        w <<= 1
    return w


def default_window(project):
    """Window of every instance whose size was not set by hand (project setting, 4 KB by default)."""
    d = project.address_map or {}
    try:
        w = parse_int(d.get("window", MIN_WINDOW))
    except ValueError:
        return MIN_WINDOW
    return w if w >= 4 and not w & (w - 1) else MIN_WINDOW


def set_default_window(project, window):
    project.address_map = dict(project.address_map or {}, window=f"0x{window:X}")


def start_of(project):
    d = project.address_map or {}
    try:
        return parse_int(d.get("start", DEFAULT_START)) & 0xFFFFFFFF
    except ValueError:
        return DEFAULT_START


def set_start(project, start):
    project.address_map = dict(project.address_map or {}, start=f"0x{start & 0xFFFFFFFF:08X}")


# ============================================================================ sizes
def _mask(w):
    return (~(w - 1)) & 0xFFFFFFFF


def _layout(project, items, start, ref_base):
    """Relative bases (to ref_base) of a bus's entries: fixed ones keep base - ref_base,
    automatic ones are placed from `start`. Returns the XbarSlave list (relative bases)."""
    sl = [X.XbarSlave(i.name, (i.base - ref_base) if i.fixed else 0, _mask(window_of(project, i)),
                      0, i.external, i.fixed) for i in items]
    X.auto_address(X.XbarSpec(slaves=sl), start)
    return sl


def content_end(project, bridge):
    """Bytes of a bridge's window in use: its own window and everything behind it."""
    try:
        sl = _layout(project, bridge.children, bridge.self_window, bridge.base)
    except ValueError:
        return 1 << 32
    return max([bridge.self_window] + [s.base + s.window for s in sl])


def span_of(project, inst):
    """Bytes used by an instance: its IP's register map, the size given for an external slave,
    or a bridge's contents."""
    if inst.bridge:
        return content_end(project, inst)
    if inst.external:
        return inst.span or 4
    ip = project.get_ip(inst.ip)
    return ip.span if ip else 4


def auto_window(project, inst):
    """Window an entry gets when its size is not set by hand."""
    if inst.bridge:
        return need_window(content_end(project, inst), default_window(project))
    return max(default_window(project), need_window(span_of(project, inst), 4))


def window_of(project, inst):
    """Address window of an entry. IPs / external slaves: their own size when it was set by hand
    (inst.window, kept when the default changes), otherwise the project default, grown to fit the
    IP. Bridges: the size set by hand, otherwise the smallest one holding their contents."""
    if inst.bridge:
        return inst.window or auto_window(project, inst)
    need = need_window(span_of(project, inst), 4)
    return max(inst.window or default_window(project), need)


def unique_name(project, stem):
    """Instance name for IP `stem`: stem_0, stem_1 … (the first number not taken at any level)."""
    names = {i.name.lower() for i in project.all_instances()}
    k = 0
    while f"{stem}_{k}".lower() in names:
        k += 1
    return f"{stem}_{k}"


# ============================================================================ levels
def path_of(project, bridge):
    """Bridges from the top down to `bridge` (inclusive)."""
    out = []
    while bridge is not None:
        out.insert(0, bridge)
        bridge = project.parent_of(bridge)
    return out


def level_name(project, bridge=None):
    return tr("Main bus") if bridge is None else bridge.name


def xbar_slaves(project, bridge=None):
    """Slave ports of the top interconnect (bridge None) or of the one behind `bridge`
    (port j = entry j of that level; a bridge is one port with its whole window)."""
    out = []
    for inst in project.level(bridge):
        w = window_of(project, inst)
        out.append(X.XbarSlave(inst.name, inst.base, _mask(w), span_of(project, inst), inst.external, inst.fixed))
    return out


def xbar_masters(project, bridge=None):
    """Masters of a level's interconnect: the top's come from the System Builder
    settings, a bridge's interconnect has the bridge as MASTER0, then the command sequencers that
    drive it (drivers_of), then its extra masters (names of blocks outside the address map)."""
    if bridge is None:
        ms = (project.interconnect or {}).get("masters") or [{"name": "hexbus"}]
        return [X.XbarMaster(m.get("name", "master")) for m in ms]
    return ([X.XbarMaster(bridge.name)] + [X.XbarMaster(d.name) for d in drivers_of(project, bridge)]
            + [X.XbarMaster(n) for n in bridge.xbar_masters])


def drivers_of(project, bridge):
    """The command sequencers whose AXI master is another master of `bridge`'s interconnect
    (IPInstance.drives), in address map order."""
    if bridge is None:
        return []
    return [b for b in project.bridges() if b.sequencer and b.drives == bridge.name and b is not bridge]


def driven(project, seq):
    """The subsystem a stand-alone command sequencer drives (None: none, or not found)."""
    if not (seq.sequencer and seq.drives):
        return None
    t = project.get_instance(seq.drives)
    return t if t is not None and t.bridge else None


def can_drive(project, seq, target):
    """True when command sequencer `seq` may be a master of `target`'s interconnect: the target is a
    subsystem inside the bus `seq` sits on (a sibling or one below it), never `seq` itself, the
    subsystem it sits in or one above it. So a sequencer only drives downwards and no loop is
    possible. The target must group slaves (not drive another subsystem itself)."""
    if not (seq.sequencer and target is not None and target.bridge) or target is seq or target.drives:
        return False
    if is_inside(project, target, seq):            # target holds seq: an ancestor
        return False
    if seq.children:
        return False
    parent = project.parent_of(seq)
    return parent is None or (target is not parent and is_inside(project, parent, target))


def drive_targets(project, seq):
    """Subsystems `seq` may drive (can_drive), in address map order."""
    return [b for b in project.bridges() if can_drive(project, seq, b)]


def xbar_module(project, bridge=None):
    if bridge is None:
        return (project.interconnect or {}).get("module") or "axil_xbar"
    return bridge.xbar_module


def xbar_spec(project, bridge=None, style=None):
    style = style or (project.interconnect or {}).get("style") or "packed"
    return X.XbarSpec(xbar_module(project, bridge), xbar_masters(project, bridge),
                      xbar_slaves(project, bridge), style)


def levels(project):
    """Every bus of the project, top first, then depth first: [None, subsystem, …]."""
    return [None] + project.bridges()


CONNECT_MODES = ("auto", "xbar", "direct")


def connect_mode(project, bridge=None):
    """How a bus is connected: "auto" (a crossbar only when it is needed), "xbar" (always a
    crossbar) or "direct" (the master port wired straight to the one slave). The main bus's mode
    is in the project's interconnect settings, a subsystem's on the subsystem."""
    d = (project.interconnect if bridge is None else bridge.xbar) or {}
    mode = d.get("connect", "auto")
    return mode if mode in CONNECT_MODES else "auto"


def needs_xbar(project, bridge=None):
    """True when a bus cannot be a direct link: more than one slave or more than one master."""
    return len(project.level(bridge)) > 1 or len(xbar_masters(project, bridge)) > 1


def decodes_address(inst):
    """True when a slave answers every address itself (DECERR outside its windows), so a master
    can be wired straight to it: a command sequencer subsystem (cmd_seq with ADDR_CHECK = 1)."""
    return bool(inst.bridge and inst.sequencer)


def has_xbar(project, bridge=None):
    """True when a bus is generated as a crossbar: always with the mode "xbar", and whenever it is
    needed (more than one slave or master). With one master and one slave the master port connects
    straight to that slave: always with the mode "direct"; with "auto" inside a subsystem, and on
    the main bus only when the slave decodes the whole address itself (a command sequencer), so no
    address reaches a slave outside its window."""
    mode = connect_mode(project, bridge)
    if mode == "xbar" or needs_xbar(project, bridge):
        return True
    if mode == "direct" or bridge is not None:
        return False
    items = project.level(None)
    return bool(items) and not decodes_address(items[0])


def xbar_levels(project):
    """The buses that are generated as crossbars, in levels() order."""
    return [b for b in levels(project) if has_xbar(project, b)]


def xbar_of(project, inst):
    """The crossbar whose slave port `inst` is reached through, and that port:
    (bus, j) with bus None for the top one. Subsystems without a crossbar are passed through."""
    while True:
        parent = project.parent_of(inst)
        if has_xbar(project, parent):
            return parent, project.level(parent).index(inst)
        if parent is None:                 # a direct main bus: no crossbar on the way
            return None, None
        inst = parent


def endpoint(project, inst):
    """What a slave port leads to: `inst`, or for a subsystem without a crossbar the entry behind
    it (followed down to an IP, an external slave or a subsystem with a crossbar)."""
    while inst.bridge and not has_xbar(project, inst) and inst.children:
        inst = inst.children[0]
    return inst


# ============================================================================ addressing
def readdress(project):
    """Give automatic entries consecutive aligned bases in list order at every level (fixed ones
    stay; the fixed ones inside a bridge move with the bridge). Returns True when a base changed;
    raises ValueError when the map does not fit in 32 bits (the map is then left as it was)."""
    keep = _bases(project)
    try:
        return _place(project, project.instances, start_of(project), 0, 0)
    except ValueError:
        _restore(project, keep)
        raise


def _bases(project):
    """(base, fixed) of every entry, to put the map back after a refused edit."""
    return [(i, i.base, i.fixed) for i, _ in project.walk()]


def _restore(project, keep):
    for inst, base, fixed in keep:
        inst.base, inst.fixed = base, fixed


def set_base(project, inst, base, fixed=True):
    """Give an entry a base typed by hand. A bridge's contents move with it: its fixed children
    keep their place inside its window (automatic ones are placed again by readdress)."""
    if not 0 <= base <= 0xFFFFFFFF:
        raise ValueError(tr("{0}: does not fit in the 32-bit address space").format(inst.name))
    delta = base - inst.base
    if inst.bridge and delta:
        children = [c for c, _ in project.walk(inst.children)]
        for c in children:
            nb = c.base + delta
            if nb < 0 or nb + window_of(project, c) > 1 << 32:
                raise ValueError(tr("{0}: does not fit in the 32-bit address space").format(c.name))
        for c in children:
            c.base += delta
    inst.base, inst.fixed = base, fixed


def _place(project, items, start, new_ref, old_ref):
    sl = _layout(project, items, start, old_ref)
    changed = False
    olds = [i.base for i in items]
    for inst, s in zip(items, sl):
        raw_base = new_ref + s.base
        if raw_base < 0 or raw_base + s.window > 1 << 32:
            raise ValueError(tr("{0} does not fit in the 32-bit address space").format(inst.name))
        nb = raw_base & 0xFFFFFFFF
        if inst.base != nb:
            inst.base = nb
            changed = True
    for inst, old in zip(items, olds):
        if inst.bridge:
            changed |= _place(project, inst.children, inst.self_window, inst.base, old)
    return changed


def overlapping(project, bridge=None):
    """Indexes (in the level) of entries whose windows overlap another one."""
    sl = xbar_slaves(project, bridge)
    bad = set()
    for i, a in enumerate(sl):
        for j in range(i):
            b = sl[j]
            if not ((a.base ^ b.base) & a.mask & b.mask):
                bad.update((i, j))
    return bad


def outside(project, bridge):
    """Indexes of a bridge's children that are not inside the forwarded part of its window."""
    w = window_of(project, bridge)
    lo, hi = bridge.base + bridge.self_window, bridge.base + w
    return {j for j, s in enumerate(xbar_slaves(project, bridge)) if s.base < lo or s.base + s.window > hi}


def _fill(project):
    return {b.name: content_end(project, b) for b in project.bridges()}


def _grew(project, err, before):
    """A fit error that is new or got worse since `before` (see _fill)."""
    b = project.get_instance(err.split(":", 1)[0])
    return b is not None and content_end(project, b) > before.get(b.name, 0)


def check_fits(project, before):
    """After an edit: the first hand-sized bridge that the edit made (more) too small, or None."""
    return next((e for e in fit_errors(project) if _grew(project, e, before)), None)


def fit_errors(project):
    """Bridges whose hand-set window is too small for their contents."""
    errs = []
    for b in project.bridges():
        if b.window and content_end(project, b) > b.window:
            errs.append(tr("{0}: contents ({1:#x} bytes) do not fit in the {2} window ({3:#x})").format(b.name, content_end(project, b), BRIDGE_LABEL, b.window))
    return errs


def validate(project):
    """Error strings of the address map (empty when it is usable)."""
    if not project.instances:
        return [tr("Address map is empty: add at least one slave to the main bus")]
    from .axilgen import RESERVED_MODULES, VERILOG_KEYWORDS, VHDL_KEYWORDS
    errs = []
    seen = set()
    for bridge in levels(project):
        items = project.level(bridge)
        sl = xbar_slaves(project, bridge)
        where = "" if bridge is None else f"{bridge.name}/"
        if bridge is not None and (bridge.self_window < 0 or bridge.self_window & (bridge.self_window - 1)):
            errs.append(tr("{0}: own window must be a power of two").format(bridge.name))
        out = outside(project, bridge) if bridge is not None else set()
        for j, (inst, s) in enumerate(zip(items, sl)):
            tag = f"{where}SLAVE{j} ({inst.name})"
            if not X.IDENT.match(inst.name or ""):
                errs.append(tr("{0}: name must start with a letter and contain only letters, digits and _").format(tag))
            if inst.name.lower() in seen:
                errs.append(tr("{0}: the same name is used twice").format(tag))
            seen.add(inst.name.lower())
            if inst.window and (inst.window < 4 or inst.window & (inst.window - 1)):
                errs.append(tr("{0}: window must be a power of two").format(tag))
            w_eff = window_of(project, inst)
            if not inst.external and not inst.bridge and project.get_ip(inst.ip) is None:
                errs.append(tr("{0}: IP definition “{1}” is not in the project").format(tag, inst.ip))
            ipd = project.get_ip(inst.ip) if inst.ip and not inst.bridge else None
            if ipd is not None and ipd.panel == "cmd_seq":
                errs.append(tr("{0}: cmd_seq is a subsystem type (Add subsystem, type Command sequencer), not a slave").format(tag))
            if w_eff >= (1 << 32) or s.base + w_eff > 1 << 32:
                errs.append(tr("{0}: does not fit in the 32-bit address space").format(tag))
            elif s.base & (w_eff - 1):
                errs.append(tr("{0}: base {1} is not aligned to its window ({2:#x})").format(tag, hex32(s.base), w_eff))
            if j in out:
                errs.append(tr("{0}: not inside the forwarded part of the {1} window ({2} – {3})").format(tag, bridge.name, hex32(bridge.base + bridge.self_window), hex32(bridge.base + window_of(project, bridge) - 1)))
            for k in range(j):
                o = sl[k]
                if not ((s.base ^ o.base) & s.mask & o.mask):
                    errs.append(tr("{0} overlaps {1}SLAVE{2} ({3})").format(tag, where, k, o.name))
        if bridge is not None and bridge.drives:
            if items:
                errs.append(tr("{0}: a sequencer that drives {1} cannot hold slaves of its own").format(bridge.name, bridge.drives))
            elif driven(project, bridge) is None:
                errs.append(tr("{0}: drives “{1}”, which is not a subsystem of the project").format(bridge.name, bridge.drives))
            elif not can_drive(project, bridge, driven(project, bridge)):
                errs.append(tr("{0}: cannot drive {1}; a sequencer drives only a subsystem beside it or below it").format(bridge.name, bridge.drives))
        elif bridge is not None and not items:
            errs.append(tr("{0}: the subsystem is empty; add at least one slave to it").format(bridge.name))
        if bridge is not None and bridge.sequencer:
            from . import cmdseq
            errs += cmdseq.check(project, bridge, window_of(project, bridge))
        if connect_mode(project, bridge) == "direct" and needs_xbar(project, bridge):
            errs.append(tr("{0}: a direct link needs one master and one slave ({1} masters, {2} slaves); choose Auto or Interconnect").format(level_name(project, bridge), len(xbar_masters(project, bridge)), len(items)))
        if has_xbar(project, bridge):
            bname = level_name(project, bridge)
            mod = xbar_module(project, bridge)
            if (not X.IDENT.match(mod) or "__" in mod or mod.endswith("_")
                    or mod.lower() in VERILOG_KEYWORDS or mod.lower() in VHDL_KEYWORDS
                    or mod.lower().removesuffix("_pk") in RESERVED_MODULES):
                errs.append(tr("{0}: interconnect module name is not valid").format(bname))
            if not 1 <= len(xbar_masters(project, bridge)) <= 16:
                errs.append(tr("{0}: an interconnect can have at most 16 masters").format(bname))
            if len(items) > 64:
                errs.append(tr("{0}: an interconnect can have at most 64 slaves").format(bname))
    errs += fit_errors(project)
    errs += module_clashes(project)
    return errs


def module_clashes(project):
    """Verilog module names that would be defined twice in the design: the interconnects
    (and their _pk wrappers), the IPs (and theirs) and the ZipCPU modules they need."""
    from .axilgen import RESERVED_MODULES
    errs = []
    style = (project.interconnect or {}).get("style") or "packed"
    owners = {}                                   # lower-case name -> [who defines it]
    for b in xbar_levels(project):
        m = xbar_module(project, b)
        what = tr("top interconnect") if b is None else tr("{0} interconnect").format(b.name)
        names = [m] + ([f"{m}_pk"] if style == "packed" else [])
        for n in names:
            owners.setdefault(n.lower(), []).append((n, what))
    for ip in project.ips:
        for n in (ip.name, f"{ip.name}_pk"):
            owners.setdefault(n.lower(), []).append((n, tr("IP {0}").format(ip.name)))
    told = set()
    for key, who in sorted(owners.items()):
        if key.endswith("_pk") and key[:-3] in told:
            continue                              # follows from the clash of the module it wraps
        if key in RESERVED_MODULES or len(who) > 1:
            told.add(key)
        if key in RESERVED_MODULES:
            errs.append(tr("Module name “{0}” ({1}) clashes with ZipCPU {2}.v").format(who[0][0], who[0][1], key))
        elif len(who) > 1:
            errs.append(tr("Module name “{0}” is defined in more than one place:").format(who[0][0]).rstrip()
                        + " " + ", ".join(sorted({w for _, w in who})))
    return errs


# ============================================================================ editing
def _settle(project):
    try:
        readdress(project)
    except ValueError:
        pass


def add_instance(project, ip_name, name=None, parent=None):
    """Place IP definition `ip_name` once more at the end of a bus (the top one, or the one behind
    bridge `parent`; automatic address); named `name` when given and free, else <ip>_0, <ip>_1 …"""
    taken = {i.name for i in project.all_instances()}
    inst = IPInstance(name if name and name not in taken else unique_name(project, ip_name), ip_name)
    project.level(parent).append(inst)
    _settle(project)
    return inst


def add_bridge(project, parent=None, self_window=0, window=0, name=None, kind="", seq=None):
    """A new subsystem at the end of a bus (kind "cmd_seq": command sequencer, 64 KB own window)."""
    if kind == "cmd_seq":
        from . import cmdseq
        self_window = cmdseq.OWN_WINDOW
    inst = IPInstance(name or unique_name(project, BRIDGE_STEM), bridge=True, self_window=self_window,
                      window=window, xbar={"module": "", "masters": []}, kind=kind, seq=seq)
    project.level(parent).append(inst)
    _settle(project)
    return inst


def is_inside(project, inst, bridge):
    """True when `bridge` is `inst` or lies somewhere below it."""
    while bridge is not None:
        if bridge is inst:
            return True
        bridge = project.parent_of(bridge)
    return False


def move(project, inst, parent, index=None):
    """Move an entry to bus `parent` (None: top) at `index` (None: the end). Moving to another bus
    makes its address automatic again (a bridge's fixed children keep their place in it).
    Returns a message about the address, or raises ValueError when the move is not possible."""
    if inst.bridge and is_inside(project, inst, parent):
        raise ValueError(tr("{0} cannot be moved into itself").format(inst.name))
    before = _fill(project)
    keep = _bases(project)
    old_parent = project.parent_of(inst)
    src = project.level(old_parent)
    pos = src.index(inst)
    src.remove(inst)
    dst = project.level(parent)
    if index is None:
        index = len(dst)
    elif old_parent is parent and index > pos:
        index -= 1                              # `index` counted the entry itself
    dst.insert(min(index, len(dst)), inst)
    note = ""
    if old_parent is not parent and inst.fixed:
        inst.fixed = False
        note = tr("{0} moved to another bus: its address is automatic again").format(inst.name)
    try:
        readdress(project)
    except ValueError:
        dst.remove(inst)
        src.insert(pos, inst)
        _restore(project, keep)
        raise
    new = [e for e in fit_errors(project) if _grew(project, e, before)]
    if new:
        dst.remove(inst)
        src.insert(pos, inst)
        _restore(project, keep)           # every address (and lock) exactly as before the move
        raise ValueError(new[0])
    return note
