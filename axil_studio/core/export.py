"""HDL export: every HDL file a project needs, in one folder.

    <export>/
      ip/
        common/          files more than one group uses (skidbuffer.v ...), one copy
        <IP>/            an IP's own sources (IPBlock.sources / its generator's), its generated
                         slave (<module>.v, <module>_pk.v) and the HDL Generator blocks of its
                         instances (<instance>_pk.v)
        <block>/         a block added by hand in the HDL Generator (e.g. the hexbus Debug Bridge)
        interconnect/    axilxbar.v, addrdecode.v and the crossbar wrappers of the address map
        cmd_seq/         cmd_seq RTL and the HDL Designer block of every sequencer subsystem
      files.f            every file above, in compile order
      export.json        what was written (path, kind, group, SHA-256)

Only HDL for the design goes in: no documents, testbenches or instance templates.

No file is written twice: an IP's sources are copied once whatever the number of its instances;
a file that two groups use goes to ip/common/; two different files with one name stop the export
(the modules would clash). A file whose content did not change is not written again, and a file
the previous export wrote that is no longer produced is deleted, only when export.json lists it
and nobody changed it since.
"""

import hashlib
import json
import os
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional

from . import axilgen as G
from . import cmdseq
from . import generators as GN
from . import hdlspec as H
from . import ipwrap as W
from . import regtemplate as T
from . import sources as SRC
from . import vhdlparse as VP
from axil_studio.i18n import tr

FORMAT = "axil-hdl-export"
MANIFEST = "export.json"
FILELIST = "files.f"
COMMON = "common"
XBAR_GROUP = "interconnect"
CMD_SEQ_GROUP = "cmd_seq"
SKIP_SUFFIXES = ("_inst.v", "_tb.v", "_inst.vhd", "_tb.vhd")          # templates and testbenches: not part of a design
HDL_EXTS = {".v", ".sv", ".vhd", ".vhdl"}


class ExportError(ValueError):
    pass


@dataclass
class Item:
    rel: str                    # path under the export folder ("ip/GPIO/axilgpio.v")
    group: str                  # folder under ip/
    kind: str                   # source | slave | block | xbar | cmd_seq
    owner: str                  # IP, instance, crossbar or subsystem it belongs to
    src: str = ""               # copied file: absolute path
    entry: str = ""             # copied file: the source entry as written (@studio/..., relative)
    make: Optional[Callable[[], str]] = None   # generated file: its text
    users: List[str] = field(default_factory=list)   # groups that need a copied file

    @property
    def name(self):
        return self.rel.rsplit("/", 1)[-1]

    def data(self) -> bytes:
        if self.make is not None:
            return self.make().encode("utf-8")
        with open(self.src, "rb") as fh:
            return fh.read()

    def text(self) -> str:
        return self.data().decode("utf-8", errors="replace")


@dataclass
class Plan:
    items: List[Item] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    groups: List[str] = field(default_factory=list)     # in export order (common first)
    rows: list = field(default_factory=list)            # generators.rows(project, gens)

    def in_group(self, group):
        return [i for i in self.items if i.group == group]

    def find(self, rel):
        return next((i for i in self.items if i.rel == rel), None)


def _sha(data: bytes):
    return hashlib.sha256(data).hexdigest()


def _has_slave(ip):
    """A register map designed in AXIL Studio gets a generated slave; an IP that brings its own HDL
    (sources) or is made by an HDL generator does not, unless it also has a full register spec."""
    return bool(ip.regspec) or not (ip.sources or ip.hdl_gen)


def plan(project, gens=None, project_dir=""):
    """What an export of `project` writes (nothing is written). `gens`: {id: Generator}."""
    gens = gens or {}
    p = Plan()
    statics: Dict[str, Item] = {}           # absolute path -> copied file
    generated: List[Item] = []
    order: List[str] = []

    def group(name):
        if name not in order:
            order.append(name)
        return name

    def add_sources(grp, owner, entries, base_dir, drop=()):
        """`drop`: file names left out (sources that every instance of the IP replaces with its own)."""
        for e in entries:
            path = SRC.resolve(e, base_dir)
            if os.path.basename(path) in drop:
                continue
            if not os.path.isfile(path):
                p.errors.append(tr("{0}: source file not found: {1}").format(owner, e))
                continue
            it = statics.get(os.path.normcase(path))
            if it is None:
                it = statics[os.path.normcase(path)] = Item("", grp, "source", owner, src=path, entry=e)
            if grp not in it.users:
                it.users.append(grp)

    def add_text(grp, kind, owner, name, make):
        generated.append(Item(f"ip/{grp}/{name}", grp, kind, owner, make=make))

    def add_slave(grp, owner, ip):
        try:
            spec = G.spec_from_ipblock(ip)
            errs = spec.validate()
            if errs:
                raise G.SpecError("; ".join(errs))
            hd = H.ip_hdlspec(spec)
            for name in H.vhdl_names(hd):
                if not name.endswith(SKIP_SUFFIXES):
                    add_text(grp, "slave", owner, name, lambda hd=hd, name=name: H.vhdl(hd, name))
            add_sources(grp, owner, SRC.SLAVE_SOURCES, "")
        except (G.SpecError, H.HdlSpecError, ValueError) as exc:
            p.errors.append(tr("{0}: the register map has errors: {1}").format(owner, exc))

    def add_ipwrap(grp, owner, defn, values, base_dir):
        w = W.build(defn, values, owner.lower(), base_dir)
        if w.errors:
            for err in w.errors:
                p.errors.append(f"{owner}: {err}")
            return
        add_sources(grp, owner, SRC.SLAVE_SOURCES, "")
        if w.core_sources:
            add_sources(grp, owner, w.core_sources, "")
        add_text(grp, "slave", owner, f"{w.name}_regs.vhd", lambda t=w.regs_vhdl: t)
        add_text(grp, "block", owner, f"{w.top_name}.vhd", lambda t=w.top_vhdl: t)
        if w.mode == "wrapper" and defn.get("packed", True):
            pk_text = VP.gen_vhdl_pack_wrapper(VP.parse_entity(w.top_vhdl), f"{w.name}_pk")
            add_text(grp, "block", owner, f"{w.name}_pk.vhd", lambda t=pk_text: t)

    # ---- IPs placed in the address map
    used: Dict[str, list] = {}
    for inst, _ in project.walk():
        if not inst.bridge and inst.ip and project.get_ip(inst.ip) is not None:
            used.setdefault(inst.ip, []).append(inst)
    p.rows = GN.rows(project, gens)
    rows = {n: (g, k) for n, g, k in p.rows}
    stored = (project.hdl_gen or {}).get("blocks", {})
    ipwrap_owners = set()
    for ipname, insts in used.items():
        ip = project.get_ip(ipname)
        grp = group(ip.name)
        if W.is_ip_definition(ip.regspec):
            param_names = {pm["name"] for pm in T.parameters(ip.regspec)}
            for i in insts:
                e = stored.get(i.name, {})
                raw_vals = e.get("params") or e.get("settings") or {}
                vals = {k: v for k, v in raw_vals.items() if k in param_names}
                add_ipwrap(grp, i.name, ip.regspec, vals, project_dir)
                ipwrap_owners.add(i.name)
            continue
        gen = gens.get(ip.hdl_gen) if ip.hdl_gen else None
        # instances with a register map of their own (made by their generator from their settings):
        # their own slave and HDL files; the IP's sources they all drop are left out
        own = [i for i in insts if project.definition_of(i) is not ip]
        drop = set()
        if own and len(own) == len(insts):
            drop = set.intersection(*(set(stored.get(i.name, {}).get("drop") or []) for i in own))
        if ip.sources:
            add_sources(grp, ip.name, ip.sources, project_dir, drop)
        elif gen is not None:
            gsrcs = gen.vhdl_sources if gen.is_vhdl and gen.vhdl_sources else gen.sources
            add_sources(grp, ip.name, gsrcs, gen.folder, drop)
        if _has_slave(ip):
            if len(own) < len(insts):
                add_slave(grp, ip.name, ip)
        elif not ip.sources and gen is None:
            p.warnings.append(tr("{0}: no HDL files listed (add its source files in the IP Library)").format(ip.name))
        for i in own:
            add_slave(grp, i.name, project.definition_of(i))
            for fname, text in sorted((stored.get(i.name, {}).get("files") or {}).items()):
                add_text(grp, "block", i.name, fname, lambda text=text: text)

    # ---- HDL Generator blocks (instances of IPs with a generator, blocks added by hand)
    for name, (gid, kind) in rows.items():
        if name in ipwrap_owners:
            continue
        gen = gens.get(gid)
        if kind == "instance":
            inst = project.get_instance(name)
            grp = group(inst.ip if inst is not None and inst.ip else name)
        else:
            grp = group(name)
        if gen is None:
            p.errors.append(tr("{0}: generator '{1}' not found").format(name, gid))
            continue
        if kind in ("block", "master"):
            gsrcs = gen.vhdl_sources if gen.is_vhdl and gen.vhdl_sources else gen.sources
            add_sources(grp, name, gsrcs, gen.folder)
        e = stored.get(name, {})
        if not e.get("params") and not e.get("regspec"):
            p.warnings.append(tr("{0}: not configured yet, the generator's defaults are used").format(name))
        if not gen.wrap:            # the generator writes the instance's HDL (its files, above)
            continue
        ext = GN.block_ext(gen)
        add_text(grp, "block", name, GN.module_name(name) + ext,
                 lambda gen=gen, name=name, e=e: GN.block_text(gen, name, e.get("params") or {}, e.get("summary", "")))
        add_text(grp, "block", name, GN.axi_module_name(name) + ext,
                 lambda gen=gen, name=name, e=e: GN.axi_block_text(gen, name, e.get("params") or {},
                                                                    e.get("summary", "")))

    # ---- interconnects
    specs = [s for s in H.project_xbar_specs(project) if s.slaves]
    if specs:
        grp = group(XBAR_GROUP)
        add_sources(grp, XBAR_GROUP, SRC.XBAR_SOURCES, "")
        for s in specs:
            errs = s.validate()
            if errs:
                p.errors.append(tr("{0}: {1}").format(s.module, "; ".join(errs)))
                continue
            xd = H.xbar_hdlspec(s)
            for name in H.vhdl_names(xd):
                add_text(grp, "xbar", s.module, name, lambda xd=xd, name=name: H.vhdl(xd, name))

    # ---- command sequencer subsystems
    seqs = [b for b in project.bridges() if b.sequencer]
    if seqs:
        grp = group(CMD_SEQ_GROUP)
        add_sources(grp, CMD_SEQ_GROUP, SRC.CMD_SEQ_SOURCES, "")
        for b in seqs:
            add_text(grp, "cmd_seq", b.name, cmdseq.pk_name(b) + ".vhd", lambda b=b: cmdseq.pk_wrapper(b, project))

    # ---- common reset_bridge.vhd whenever any VHDL is exported
    has_vhdl = any(os.path.splitext(it.src)[1].lower() in (".vhd", ".vhdl") for it in statics.values()) or \
        any(os.path.splitext(it.name)[1].lower() in (".vhd", ".vhdl") for it in generated)
    if has_vhdl:
        add_sources(COMMON, COMMON, [SRC.RESET_BRIDGE_SOURCE], "")

    # ---- one copy per file: shared ones to ip/common/, then check names
    for it in statics.values():
        it.group = COMMON if len(it.users) > 1 else it.users[0]
        it.rel = f"ip/{it.group}/{os.path.basename(it.src)}"
    by_name: Dict[str, Item] = {}
    keep: List[Item] = []
    for it in list(statics.values()) + generated:
        key = it.name.lower()
        other = by_name.get(key)
        if other is None:
            by_name[key] = it
            keep.append(it)
            continue
        same = False
        try:
            same = other.make is None and it.make is None and other.data() == it.data()
        except OSError:
            pass
        if same:            # the same file from two places: one copy, shared
            for u in it.users:
                if u not in other.users:
                    other.users.append(u)
            other.group, other.rel = COMMON, f"ip/{COMMON}/{other.name}"
            continue
        p.errors.append(tr("Two different files named {0}: {1} ({2}) and {3} ({4})").format(
            it.name, other.entry or other.rel, other.owner, it.entry or it.rel, it.owner))
    by_stem: Dict[str, Item] = {}
    for it in keep:
        stem, ext = os.path.splitext(it.name)
        if ext.lower() not in HDL_EXTS:
            continue
        skey = stem.lower()
        other = by_stem.get(skey)
        if other is not None and other.name.lower() != it.name.lower():
            p.errors.append(tr("Conflicting HDL files for '{0}': {1} ({2}) and {3} ({4})").format(
                stem, other.entry or other.rel, other.owner, it.entry or it.rel, it.owner))
        else:
            by_stem[skey] = it
    groups = ([COMMON] if any(i.group == COMMON for i in keep) else []) + order
    rank = {g: k for k, g in enumerate(groups)}
    # a generated slave needs nothing but common files (an IP's own top may instantiate it, as
    # ARINC429's VHDL does): first; then the sources in their list order (compile order), then the
    # files made around them (crossbar and sequencer wrappers, generator blocks)
    kinds = {"slave": 0, "source": 1, "xbar": 2, "cmd_seq": 2, "block": 2}
    seq = {id(it): k for k, it in enumerate(keep)}
    keep.sort(key=lambda i: (rank[i.group], kinds[i.kind], seq[id(i)]))
    p.items, p.groups = keep, [g for g in groups if any(i.group == g for i in keep)]
    return p


# ============================================================================ write
def read_manifest(root):
    try:
        with open(os.path.join(root, MANIFEST), encoding="utf-8") as fh:
            d = json.load(fh)
        return d if d.get("format") == FORMAT else None
    except (OSError, ValueError):
        return None


def write(pl: Plan, root, generator="", only=None):
    """Write the planned files into `root`. Returns {"written", "unchanged", "removed", "kept"}:
    paths relative to `root`; `kept`: files of the previous export that are no longer produced but
    were changed by hand, so they stay.
    `only`: the paths (Item.rel) to write, for an export of some blocks: the other files of the folder
    stay as they are (nothing is removed) and keep their place in export.json and files.f."""
    if pl.errors:
        raise ExportError("\n".join(pl.errors))
    res = {"written": [], "unchanged": [], "removed": [], "kept": []}
    files = []
    os.makedirs(root, exist_ok=True)
    old = read_manifest(root)
    if only is not None:
        only = set(only)
        before = {e.get("path"): e for e in (old or {}).get("files", [])}
        for it in pl.items:
            if it.rel not in only:
                e = before.get(it.rel)
                if e is not None and os.path.isfile(os.path.join(root, *it.rel.split("/"))):
                    files.append(e)
    for it in pl.items:
        if only is not None and it.rel not in only:
            continue
        data = it.data()
        path = os.path.join(root, *it.rel.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        try:
            with open(path, "rb") as fh:
                same = fh.read() == data
        except OSError:
            same = False
        if same:
            res["unchanged"].append(it.rel)
        else:
            with open(path, "wb") as fh:
                fh.write(data)
            res["written"].append(it.rel)
        e = {"path": it.rel, "kind": it.kind, "group": it.group, "owner": it.owner, "sha256": _sha(data)}
        if it.entry:
            e["source"] = it.entry
        files.append(e)
    new = {it.rel for it in pl.items}
    for e in ((old or {}).get("files", []) if only is None else []):
        rel = e.get("path", "")
        if not rel or rel in new or ".." in rel.split("/") or os.path.isabs(rel):
            continue
        path = os.path.join(root, *rel.split("/"))
        try:
            with open(path, "rb") as fh:
                changed = _sha(fh.read()) != e.get("sha256")
        except OSError:
            continue
        if changed:
            res["kept"].append(rel)
        else:
            os.remove(path)
            res["removed"].append(rel)
    ipdir = os.path.join(root, "ip")
    for dirpath, _dirs, _files in sorted(os.walk(ipdir), key=lambda w: -len(w[0])):
        if dirpath != ipdir and not os.listdir(dirpath):
            os.rmdir(dirpath)
    order = {it.rel: k for k, it in enumerate(pl.items)}
    files.sort(key=lambda e: order.get(e["path"], len(order)))
    with open(os.path.join(root, FILELIST), "w", encoding="utf-8", newline="\n") as fh:
        fh.write("".join(e["path"] + "\n" for e in files))
    manifest = {"format": FORMAT, "version": 1, "files": files}
    if generator:
        manifest["generator"] = generator
    with open(os.path.join(root, MANIFEST), "w", encoding="utf-8", newline="\n") as fh:
        json.dump(manifest, fh, indent=1, ensure_ascii=False)
        fh.write("\n")
    return res


def status(pl: Plan, root):
    """{rel: "new" | "changed" | "same"} of the planned files against the export folder."""
    out = {}
    for it in pl.items:
        path = os.path.join(root, *it.rel.split("/")) if root else ""
        try:
            with open(path, "rb") as fh:
                old = fh.read()
        except OSError:
            out[it.rel] = "new"
            continue
        try:
            out[it.rel] = "same" if old == it.data() else "changed"
        except (OSError, ValueError):
            out[it.rel] = "changed"
    return out


# ============================================================================ blocks (HDL Generator list)
SECTIONS = ("slaves", "masters", "xbars", "seqs", "hand")


@dataclass
class Block:
    """One block of the design as the HDL Generator lists it, with the export files that belong to it
    (shared sources included, so exporting the block alone gives everything it needs)."""
    key: str                    # unique: "<kind>:<name>"
    section: str                # SECTIONS
    name: str
    kind: str                   # slave | source | instance | master | external | xbar | seq | block
    group: str = ""             # folder under ip/
    gen: str = ""               # generator id
    base: Optional[int] = None  # address in the address map
    configured: bool = True     # a generator block with stored settings
    ip: str = ""                # project IP it comes from
    files: List[Item] = field(default_factory=list)

    @property
    def rels(self):
        return [f.rel for f in self.files]


def blocks(project, pl: Plan):
    """[Block] of the project, in section order (SECTIONS)."""
    stored = (project.hdl_gen or {}).get("blocks", {})
    rows = {n: (g, k) for n, g, k in pl.rows}

    def of(groups, owners=None):
        """Items of `groups` (and of ip/common/ used by them), optionally only those of `owners`
        among the generated ones."""
        out = []
        for it in pl.items:
            if it.group in groups:
                if owners is None or it.kind == "source" or it.owner in owners:
                    out.append(it)
            elif it.group == COMMON and any(u in groups for u in it.users):
                out.append(it)
        return out

    out: List[Block] = []
    used = []
    for inst, _ in project.walk():
        d = project.get_ip(inst.ip) if inst.ip and not inst.bridge else None
        if d is not None:
            used.append((inst, d))
    done = set()
    for inst, ip in used:
        if ip.name in done:
            continue
        insts = [i for i, d in used if d is ip]
        gen_insts = [i for i in insts if rows.get(i.name, ("", ""))[1] == "instance"]
        if gen_insts or W.is_ip_definition(ip.regspec):
            for i in (gen_insts if gen_insts else insts):
                e = stored.get(i.name, {})
                owners = {i.name} if (W.is_ip_definition(ip.regspec) or project.definition_of(i) is not ip) else {ip.name, i.name}
                gid = rows[i.name][0] if i.name in rows else ""
                conf = bool(e.get("params") or e.get("regspec")) if gid else True
                bkind = "instance" if gid else "slave"
                out.append(Block(f"{bkind}:{i.name}", "slaves", i.name, bkind, ip.name, gid,
                                 i.base, conf, ip.name, of({ip.name}, owners)))
            done.add(ip.name)
            continue
        kind = "slave" if _has_slave(ip) else "source"
        out.append(Block(f"{kind}:{ip.name}", "slaves", ip.name, kind, ip.name, "", insts[0].base, True, ip.name,
                         of({ip.name})))
        done.add(ip.name)
    for name, gid, _where in GN.masters(project):
        kind = "master" if gid else "external"
        out.append(Block(f"{kind}:{name}", "masters", name, kind, name if gid else "", gid, None,
                         bool(stored.get(name, {}).get("params")) if gid else True, "",
                         of({name}) if gid else []))
    xb = [it for it in pl.items if it.kind == "xbar"]
    for mod in dict.fromkeys(it.owner for it in xb):
        out.append(Block(f"xbar:{mod}", "xbars", mod, "xbar", XBAR_GROUP, files=of({XBAR_GROUP}, {mod})))
    for b in (x for x in project.bridges() if x.sequencer):
        out.append(Block(f"seq:{b.name}", "seqs", b.name, "seq", CMD_SEQ_GROUP, base=b.base,
                         files=of({CMD_SEQ_GROUP}, {b.name})))
    for name, (gid, kind) in rows.items():
        if kind == "block":
            out.append(Block(f"block:{name}", "hand", name, "block", name, gid, None,
                             bool(stored.get(name, {}).get("params")), "", of({name})))
    order = {s: k for k, s in enumerate(SECTIONS)}
    out.sort(key=lambda b: order[b.section])
    return out
