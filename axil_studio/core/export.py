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
from . import sources as SRC
from axil_studio.i18n import tr

FORMAT = "axil-hdl-export"
MANIFEST = "export.json"
FILELIST = "files.f"
COMMON = "common"
XBAR_GROUP = "interconnect"
CMD_SEQ_GROUP = "cmd_seq"
SKIP_SUFFIXES = ("_inst.v", "_tb.v")          # templates and testbenches: not part of a design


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

    def add_sources(grp, owner, entries, base_dir, made=None):
        """`made`: {file name: text} made by the IP's generator, in place of the source of that name."""
        made = dict(made or {})
        for e in entries:
            path = SRC.resolve(e, base_dir)
            text = made.pop(os.path.basename(path), None)
            if text is not None:
                key = os.path.normcase(path)
                statics[key] = Item("", grp, "source", owner, src=path, entry=e, make=lambda text=text: text,
                                    users=[grp])
                continue
            if not os.path.isfile(path):
                p.errors.append(tr("{0}: source file not found: {1}").format(owner, e))
                continue
            it = statics.get(os.path.normcase(path))
            if it is None:
                it = statics[os.path.normcase(path)] = Item("", grp, "source", owner, src=path, entry=e)
            if grp not in it.users:
                it.users.append(grp)
        for fname, text in made.items():           # made files that replace no source: after them
            statics[f"\0{grp}/{fname}"] = Item("", grp, "source", owner, src=os.path.join(base_dir or "", fname),
                                                make=lambda text=text: text, users=[grp])

    def add_text(grp, kind, owner, name, make):
        generated.append(Item(f"ip/{grp}/{name}", grp, kind, owner, make=make))

    # ---- IPs placed in the address map
    used = []
    for inst, _ in project.walk():
        d = project.definition_of(inst)
        if d is not None and not inst.bridge and d.name not in used:
            used.append(d.name)
    p.rows = GN.rows(project, gens)
    rows = {n: (g, k) for n, g, k in p.rows}
    stored = (project.hdl_gen or {}).get("blocks", {})
    for ip in (project.get_ip(n) for n in used):
        grp = group(ip.name)
        gen = gens.get(ip.hdl_gen) if ip.hdl_gen else None
        made = stored.get(ip.name, {}).get("files") if rows.get(ip.name, ("", ""))[1] == "ip" else None
        if ip.sources:
            add_sources(grp, ip.name, ip.sources, project_dir, made)
        elif gen is not None:
            add_sources(grp, ip.name, gen.sources, gen.folder, made)
        elif made:
            add_sources(grp, ip.name, [], project_dir, made)
        if _has_slave(ip):
            try:
                spec = G.spec_from_ipblock(ip)
                errs = spec.validate()
                if errs:
                    raise G.SpecError("; ".join(errs))
                hd = H.ip_hdlspec(spec)
                for name in H.verilog_names(hd):
                    if not name.endswith(SKIP_SUFFIXES):
                        add_text(grp, "slave", ip.name, name, lambda hd=hd, name=name: H.verilog(hd, name))
                add_sources(grp, ip.name, SRC.SLAVE_SOURCES, "")
            except (G.SpecError, H.HdlSpecError, ValueError) as exc:
                p.errors.append(tr("{0}: the register map has errors: {1}").format(ip.name, exc))
        elif not ip.sources and gen is None:
            p.warnings.append(tr("{0}: no HDL files listed (add its source files in the IP Library)").format(ip.name))

    # ---- HDL Generator blocks (instances of IPs with a generator, blocks added by hand)
    for name, (gid, kind) in rows.items():
        gen = gens.get(gid)
        if kind == "ip":            # configured as a whole: its files are among the IP's sources above
            if not stored.get(name):
                p.warnings.append(tr("{0}: not configured yet, the generator's defaults are used").format(name))
            continue
        if kind == "instance":
            inst = project.get_instance(name)
            d = project.definition_of(inst) if inst is not None else None
            grp = group(d.name if d is not None else name)
        else:
            grp = group(name)
        if gen is None:
            p.errors.append(tr("{0}: generator '{1}' not found").format(name, gid))
            continue
        if kind in ("block", "master"):
            add_sources(grp, name, gen.sources, gen.folder)
        e = stored.get(name, {})
        if not e.get("params"):
            p.warnings.append(tr("{0}: not configured yet, the generator's defaults are used").format(name))
        add_text(grp, "block", name, GN.module_name(name) + ".v",
                 lambda gen=gen, name=name, e=e: GN.block_text(gen, name, e.get("params") or {}, e.get("summary", "")))
        add_text(grp, "block", name, GN.axi_module_name(name) + ".v",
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
            for name in H.verilog_names(xd):
                add_text(grp, "xbar", s.module, name, lambda xd=xd, name=name: H.verilog(xd, name))

    # ---- command sequencer subsystems
    seqs = [b for b in project.bridges() if b.sequencer]
    if seqs:
        grp = group(CMD_SEQ_GROUP)
        add_sources(grp, CMD_SEQ_GROUP, SRC.CMD_SEQ_SOURCES, "")
        for b in seqs:
            add_text(grp, "cmd_seq", b.name, cmdseq.pk_name(b) + ".v", lambda b=b: cmdseq.pk_wrapper(b, project))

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
        d = project.definition_of(inst)
        if d is not None and not inst.bridge:
            used.append((inst, d))
    done = set()
    for inst, ip in used:
        if ip.name in done:
            continue
        insts = [i for i, d in used if d is ip]
        gen_insts = [i for i in insts if rows.get(i.name, ("", ""))[1] == "instance"]
        if gen_insts:
            for i in gen_insts:
                out.append(Block(f"instance:{i.name}", "slaves", i.name, "instance", ip.name, rows[i.name][0], i.base,
                                 bool(stored.get(i.name, {}).get("params")), ip.name, of({ip.name}, {ip.name, i.name})))
            done.add(ip.name)
            continue
        if rows.get(ip.name, ("", ""))[1] == "ip":
            out.append(Block(f"ip:{ip.name}", "slaves", ip.name, "ip", ip.name, rows[ip.name][0], insts[0].base,
                             bool(stored.get(ip.name)), ip.name, of({ip.name})))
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
