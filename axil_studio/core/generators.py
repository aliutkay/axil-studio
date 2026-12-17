"""HDL generators: a separate application per kind of IP that turns meaningful settings (clock, baud
rate, line type, number of pins ...) into the IP's parameter values. AXIL Studio then writes
<instance>_pk.v: the IP with packed AXI ports and no parameters (no generics for a VHDL top), the
values built in, one module per instance so two instances can have different settings.

An IP definition names its generator (`IPBlock.hdl_gen`, kept in the project and in IP libraries).
The application lives in a folder with an `axil-generator.json` manifest:

    {"format": "axil-generator", "protocol": 1, "id": "uart", "version": "1.0.0",
     "title": {"en": "UART generator", "tr": "UART üreteci"}, "desc": "...",
     "module": "axiluart_phy", "source": "../hdl/axiluart_phy.v",
     "command": ["{python}", "gen.py"]}

`module` is the Verilog module the block wraps; `source` its file (relative to the manifest);
`sources` (optional) every HDL file the module needs, in compile order (relative to the manifest,
or "@studio/..." for files shipped with AXIL Studio); without it `source` alone. The
generators are looked for where the IP interfaces are (interfaces.search_folders: settings folders,
library folders) and in <AXIL Studio>/generators.

Protocol (the application is started in its folder, generators/sdk on PYTHONPATH):
    <command> --in IN.json --out OUT.json [--batch] [--lang tr]
IN:  {"name": "UART1", "ip": "uart", "base": 327680, "settings": {...}}  (settings {} = defaults;
     a generator with "wrap": false also gets "module": the name of the instance's slave module)
OUT: {"settings": {...}, "params": {"INITIAL_SETUP": "31'd434", ...}, "summary": "115200 8N1 ..."}
With --batch the application computes OUT from the settings without a window (Generate all).
Exit code 0 = OUT written; the window's Cancel exits with 3 and writes nothing; other codes are
errors (stderr says why).

An IP whose settings change more than parameter values (its register map, its own top file) has a
generator with `"wrap": false`: it writes the instance's HDL itself, so no <instance>_pk.v is made
(`module` and `source` may be left out). Every instance has its own settings, so two instances can
differ (e.g. 2 and 4 RX channels). IN adds "module": the name the instance's slave module must have
(<instance>_axil; axil_gen.REQUEST in the SDK). OUT may add:
    "regspec": {...}   the instance's register spec for these settings (axilgen.ModuleSpec, module as
                       given): its register map (Debug Bridge, C header, address window, generated slave)
    "files": {"<instance>_ip.vhd": "..."}   HDL files of the instance, exported after the IP's sources
    "drop": ["arinc429_ip.vhd"]   IP sources the instance does not use (left out of the export when
                       no instance uses them)

This module has no Qt.
"""

import json
import os
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from typing import Dict, List

from axil_studio import ROOT
from axil_studio.i18n import tr

MANIFEST = "axil-generator.json"
FORMAT = "axil-generator"
PROTOCOL = 1
BUILTIN_DIR = os.path.join(ROOT, "generators")
SDK_DIR = os.path.join(BUILTIN_DIR, "sdk")
CANCELLED = 3


class GeneratorError(ValueError):
    pass


@dataclass
class Generator:
    id: str
    title: object
    module: str
    source: str                 # absolute path of the module's Verilog file
    command: List[str]
    folder: str
    desc: object = ""
    version: str = ""
    protocol: int = PROTOCOL
    shadowed: List[str] = field(default_factory=list)
    sources: List[str] = field(default_factory=list)   # absolute paths: the module's HDL in compile order
    wrap: bool = True           # False: the generator writes the instance's HDL (no <instance>_pk.v)
    vhdl_source: str = ""       # optional absolute path of the module's VHDL entity file
    vhdl_pk: str = ""           # optional absolute path of the module's VHDL _pk entity file
    vhdl_sources: List[str] = field(default_factory=list)   # optional VHDL sources in compile order

    @property
    def is_vhdl(self) -> bool:
        return bool(self.vhdl_source or self.vhdl_pk or self.source.lower().endswith((".vhd", ".vhdl")))

    @staticmethod
    def _text(v, lang):
        if isinstance(v, dict):
            return v.get(lang) or v.get("en") or next(iter(v.values()), "")
        return str(v or "")

    def label(self, lang="en"):
        return self._text(self.title, lang) or self.id

    def description(self, lang="en"):
        return self._text(self.desc, lang)

    def argv(self):
        out = []
        for i, part in enumerate(self.command):
            part = str(part).replace("{python}", sys.executable).replace("{folder}", self.folder)
            if i > 0 and not os.path.isabs(part) and os.path.exists(os.path.join(self.folder, part)):
                part = os.path.join(self.folder, part)
            out.append(part)
        return out


def load_manifest(path):
    with open(path, encoding="utf-8") as fh:
        d = json.load(fh)
    if not isinstance(d, dict) or d.get("format") != FORMAT:
        raise GeneratorError(f"{path}: not an HDL generator manifest")
    gid, cmd = str(d.get("id", "")).strip(), d.get("command")
    module, source = str(d.get("module", "")).strip(), str(d.get("source", "")).strip()
    wrap = d.get("wrap", True)
    if not isinstance(wrap, bool):
        raise GeneratorError(f"{path}: 'wrap' must be true or false")
    if not gid or not isinstance(cmd, list) or not cmd or (wrap and (not module or not source)):
        raise GeneratorError(f"{path}: 'id', 'module', 'source' and 'command' (a list) are required")
    folder = os.path.dirname(os.path.abspath(path))
    src = "" if not source else source if os.path.isabs(source) else os.path.normpath(os.path.join(folder, source))
    from axil_studio.core import sources as SRC
    srcs = [SRC.resolve(x, folder) for x in d.get("sources", []) if str(x).strip()] or ([src] if src else [])
    vhdl_src_raw = str(d.get("vhdl_source", "")).strip()
    vhdl_pk_raw = str(d.get("vhdl_pk", "")).strip()
    vhdl_src = SRC.resolve(vhdl_src_raw, folder) if vhdl_src_raw else (src if src.lower().endswith((".vhd", ".vhdl")) else "")
    vhdl_pk = SRC.resolve(vhdl_pk_raw, folder) if vhdl_pk_raw else ""
    vhdl_srcs = [SRC.resolve(x, folder) for x in d.get("vhdl_sources", []) if str(x).strip()]
    if not vhdl_srcs:
        vhdl_srcs = list(srcs) if src.lower().endswith((".vhd", ".vhdl")) else ([vhdl_src] if vhdl_src else [])
    return Generator(gid, d.get("title") or gid, module, src, [str(c) for c in cmd], folder,
                     d.get("desc", ""), str(d.get("version", "")), int(d.get("protocol", PROTOCOL)),
                     sources=srcs, wrap=wrap, vhdl_source=vhdl_src, vhdl_pk=vhdl_pk, vhdl_sources=vhdl_srcs)


def _manifests(folder, depth=2):
    if not folder or not os.path.isdir(folder):
        return []
    found = []
    if os.path.isfile(os.path.join(folder, MANIFEST)):
        found.append(os.path.join(folder, MANIFEST))
    if depth > 0:
        try:
            subs = sorted(e.path for e in os.scandir(folder) if e.is_dir() and not e.name.startswith((".", "__")))
        except OSError:
            subs = []
        for sub in subs:
            found += _manifests(sub, depth - 1)
    return found


def discover(settings_folders=(), library_paths=()):
    """({id: Generator}, [errors]): the IP interface folders, the library folders, then the built-in ones."""
    from axil_studio import interfaces
    folders = [f for f, _ in interfaces.search_folders(settings_folders, library_paths)
               if os.path.normcase(os.path.abspath(f)) != os.path.normcase(os.path.abspath(interfaces.BUILTIN_DIR))]
    folders.append(BUILTIN_DIR)
    found: Dict[str, Generator] = {}
    errors = []
    seen = set()
    for folder in folders:
        for path in _manifests(folder):
            key = os.path.normcase(os.path.abspath(path))
            if key in seen:
                continue
            seen.add(key)
            try:
                g = load_manifest(path)
            except (OSError, ValueError, TypeError) as exc:
                errors.append(str(exc))
                continue
            if g.id in found:
                found[g.id].shadowed.append(g.folder)
            else:
                found[g.id] = g
    return found, errors


# ----------------------------------------------------------------------------- project side
def module_name(name):
    """The block of an instance / block called `name`: <name>_pk (lower case)."""
    return f"{name.lower()}_pk"


def blocks(project):
    """{name: entry} of the project's HDL generator settings (created when missing)."""
    if project.hdl_gen is None:
        project.hdl_gen = {}
    return project.hdl_gen.setdefault("blocks", {})


# bus masters of the System Builder whose name says which generator makes them
MASTER_GENERATORS = {"hexbus": "hexbus_axil_top"}


def masters(project):
    """[(name, generator id or "", where)] of the bus masters the System Builder lists:
    the main bus's (where = "") and the extra masters of subsystems (where = subsystem name). The
    generator: the master's own "generator", a block stored for it, or MASTER_GENERATORS."""
    stored = (project.hdl_gen or {}).get("blocks", {})
    out, seen = [], set()

    def add(m, where):
        m = m if isinstance(m, dict) else {"name": str(m)}
        name = str(m.get("name", "")).strip()
        if not name or name in seen:
            return
        seen.add(name)
        gid = m.get("generator") or stored.get(name, {}).get("generator") or MASTER_GENERATORS.get(name.lower(), "")
        out.append((name, gid, where))

    if any(True for _ in project.walk()):
        for m in (project.interconnect or {}).get("masters") or [{"name": "hexbus"}]:
            add(m, "")
    for b in project.bridges():
        if not b.sequencer:
            continue
        for m in b.xbar_masters:
            add(m, b.name)
    return out


def rows(project, gens=None):
    """[(name, generator id, kind)] the HDL Generator makes blocks for: address-map instances whose IP
    has a generator ("instance"), the bus masters of the System Builder that have one
    ("master", e.g. the hexbus Debug Bridge), then the blocks added by hand ("block").
    `gens` is not needed (kept for callers that pass it)."""
    out = []
    for inst, _ in project.walk():
        d = project.definition_of(inst)
        if d is not None and getattr(d, "hdl_gen", "") and not inst.bridge:
            out.append((inst.name, d.hdl_gen, "instance"))
    names = {n for n, _, _ in out}
    for name, gid, _where in masters(project):
        if gid and name not in names:
            out.append((name, gid, "master"))
            names.add(name)
    for name, e in sorted((project.hdl_gen or {}).get("blocks", {}).items()):
        if e.get("free") and name not in names:
            out.append((name, e.get("generator", ""), "block"))
    return out


def row_of(project, name, gens=None):
    """The row of block `name` (None: no generator makes it)."""
    return next((r for r in rows(project, gens) if r[0] == name), None)


def slave_module(name):
    """The slave module of an instance whose generator makes its register map: <name>_axil."""
    return f"{name.lower()}_axil"


def rename_block(project, old, new):
    """An instance was renamed: its generator settings follow it (made again at the next export,
    with the new module names)."""
    b = (project.hdl_gen or {}).get("blocks") or {}
    if old in b and new not in b:
        b[new] = b.pop(old)


def instance_base(project, name):
    inst = project.get_instance(name)
    return inst.base if inst is not None else 0


def app_command(gen, infile, outfile, batch=False, lang="en"):
    """(argv, env) to start the generator application."""
    argv = gen.argv() + ["--in", infile, "--out", outfile] + (["--batch"] if batch else []) + ["--lang", lang]
    env = dict(os.environ)
    env["PYTHONPATH"] = SDK_DIR + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    return argv, env


def request(project, name, gen):
    e = blocks(project).get(name, {})
    req = {"name": name, "ip": gen.module or name, "base": instance_base(project, name),
           "settings": dict(e.get("settings") or {})}
    if not gen.wrap:                # the name of the instance's slave module (the generator's files use it)
        req["module"] = slave_module(name)
    return req


def run_batch(gen, req, timeout=60, lang="en"):
    """Run the application without a window; returns its OUT data (GeneratorError on failure)."""
    with tempfile.TemporaryDirectory(prefix="axilgen_") as tmp:
        fin, fout = os.path.join(tmp, "in.json"), os.path.join(tmp, "out.json")
        with open(fin, "w", encoding="utf-8") as fh:
            json.dump(req, fh)
        argv, env = app_command(gen, fin, fout, True, lang)
        try:
            r = subprocess.run(argv, cwd=gen.folder, env=env, capture_output=True, text=True, timeout=timeout)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise GeneratorError(tr("{0}: could not run the generator: {1}").format(req["name"], exc)) from exc
        if r.returncode != 0 or not os.path.isfile(fout):
            raise GeneratorError(tr("{0}: the generator failed: {1}").format(
                req["name"], (r.stderr or r.stdout).strip()[-500:] or r.returncode))
        return read_result(fout)


def read_result(path):
    with open(path, encoding="utf-8") as fh:
        out = json.load(fh)
    if not isinstance(out, dict) or not isinstance(out.get("params"), dict):
        raise GeneratorError(tr("The generator gave no parameter values"))
    if out.get("regspec") is not None and not isinstance(out["regspec"], dict):
        raise GeneratorError(tr("The generator gave a register spec that is not valid"))
    drop = out.get("drop")
    if drop is not None and (not isinstance(drop, list) or not all(isinstance(x, str) for x in drop)):
        raise GeneratorError(tr("The generator gave files that are not valid"))
    files = out.get("files")
    if files is not None:
        if not isinstance(files, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in files.items()):
            raise GeneratorError(tr("The generator gave files that are not valid"))
        for k in files:
            if not k or k != os.path.basename(k) or k in (".", "..") or "/" in k or "\\" in k:
                raise GeneratorError(tr("The generator gave a file name that is not valid: {0}").format(k))
    return out


def check_regspec(name, regspec):
    """GeneratorError unless `regspec` is a register spec without errors."""
    from . import axilgen as G
    try:
        spec = G.ModuleSpec.from_dict(regspec)
        errs = spec.validate()
    except (G.SpecError, TypeError, KeyError, AttributeError, ValueError, OverflowError) as exc:
        errs = [str(exc)]
    if errs:
        raise GeneratorError(tr("{0}: the generator gave a register map with errors: {1}").format(name, "; ".join(errs)))


def store(project, name, gen_id, result, free=False):
    """Keep a generator's result in the project (settings, params, summary; the register map, files
    and dropped sources of an instance whose generator writes its HDL). The register map becomes the
    instance's own (Project.definition_of); the address map follows."""
    if result.get("regspec") is not None:
        check_regspec(name, result["regspec"])
    e = blocks(project).setdefault(name, {})
    e.update({"generator": gen_id, "settings": result.get("settings") or {},
              "params": {k: str(v) for k, v in result["params"].items()},
              "summary": str(result.get("summary", ""))})
    for key in ("info", "shown"):   # computed values / labelled settings: what the System Builder shows
        rows = result.get(key)
        if isinstance(rows, list) and all(isinstance(r, (list, tuple)) and len(r) == 2 for r in rows):
            e[key] = [[str(a), str(b)] for a, b in rows]
        else:
            e.pop(key, None)
    for key, conv in (("regspec", dict), ("files", dict), ("drop", list)):
        if result.get(key):
            e[key] = conv(result[key])
        else:
            e.pop(key, None)
    if free:
        e["free"] = True
    if result.get("regspec") is not None:
        from . import addrmap
        try:
            addrmap.readdress(project)
        except ValueError:
            pass
    return e


def block_ext(gen):
    """File extension of generated wrapper blocks for `gen`."""
    return ".vhd" if gen.is_vhdl else ".v"


def block_text(gen, name, params, summary=""):
    """<name>_pk.vhd (or .v for unconverted blocks) with the parameter/generic values built in."""
    if gen.is_vhdl:
        return vhdl_block_text(gen, name, params, summary=summary, packed=True)
    from . import axilpack
    with open(gen.source, encoding="utf-8", errors="replace") as fh:
        info = axilpack.parse_module(fh.read(), gen.module)
    text = axilpack.gen_pack_wrapper(info, module_name(name), params)
    note = f"// HDL Generator ({gen.id}): block of {name}" + (f": {summary}" if summary else "") + "\n"
    return text.replace("// HDL Designer block:", note + "// HDL Designer block:", 1)


def axi_module_name(name):
    """The plain-AXI block of an instance / block: <name>_axi (lower case)."""
    return f"{name.lower()}_axi"


def axi_block_text(gen, name, params, summary=""):
    """<name>_axi.vhd (or .v for unconverted blocks): the module with plain AXI ports and the
    parameter/generic values built in (for Libero, Quartus ...; <name>_pk is the HDL Designer block)."""
    if gen.is_vhdl:
        return vhdl_block_text(gen, name, params, summary=summary, packed=False)
    from . import axilpack
    with open(gen.source, encoding="utf-8", errors="replace") as fh:
        info = axilpack.parse_module(fh.read(), gen.module)
    text = axilpack.gen_fixed_wrapper(info, axi_module_name(name), params)
    note = f"// HDL Generator ({gen.id}): block of {name}" + (f": {summary}" if summary else "") + "\n"
    return note + text


def write_block(gen, name, params, outdir, summary=""):
    path = os.path.join(outdir, module_name(name) + block_ext(gen))
    text = block_text(gen, name, params, summary)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    return path


def _vhdl_entity(gen, packed=True):
    """Parse the VHDL entity (packed `_pk` wrapper or core) for `gen`."""
    from . import vhdlparse
    path = gen.vhdl_pk if packed else gen.vhdl_source
    kind = "vhdl_pk" if packed else "vhdl_source"
    if not path or not os.path.isfile(path):
        raise GeneratorError(tr("{0}: no VHDL entity configured ({1})").format(gen.id, kind))
    with open(path, encoding="utf-8", errors="replace") as fh:
        entities = vhdlparse.parse_entities(fh.read())
    if not entities:
        raise GeneratorError(tr("{0}: no VHDL entity found in {1}").format(gen.id, path))
    want = (f"{gen.module}_pk" if packed else gen.module).lower() if gen.module else ""
    if want:
        for ent in entities:
            if ent.name.lower() == want:
                return ent
    return entities[0]


def vhdl_generic_map(gen, params, packed=True, indent="        "):
    """VHDL `generic map (...)` clause for `gen` and Verilog-style `params`."""
    from . import vhdlparse
    return vhdlparse.format_generic_map(_vhdl_entity(gen, packed=packed), params, indent=indent)


def vhdl_inst_text(gen, name, params, packed=True, port_map=None, summary="", indent="    "):
    """VHDL-93 direct entity instantiation (`entity work.<entity>`) with typed `generic map`."""
    from . import vhdlparse
    entity = _vhdl_entity(gen, packed=packed)
    inst = vhdlparse.gen_vhdl_inst(entity, f"u_{name.lower()}", params=params, port_map=port_map, indent=indent)
    if summary:
        clean = vhdlparse._ascii_comment(summary)
        if clean:
            return f"{indent}-- HDL Generator ({gen.id}): {name}: {clean}\n{inst}"
    return inst


def vhdl_block_text(gen, name, params, summary="", packed=True):
    """<name>_pk.vhd (packed=True) or <name>_axi.vhd (packed=False) instantiating the VHDL
    entity with a typed `generic map`."""
    from . import vhdlparse
    wrapper = module_name(name) if packed else axi_module_name(name)
    if packed and not gen.vhdl_pk:
        entity = _vhdl_entity(gen, packed=False)
        return vhdlparse.gen_vhdl_pack_wrapper(entity, wrapper, params=params, summary=summary)
    entity = _vhdl_entity(gen, packed=packed)
    return vhdlparse.gen_vhdl_wrapper(entity, wrapper, params=params, summary=summary)


def write_vhdl_block(gen, name, params, outdir, summary="", packed=True):
    """Write <name>_pk.vhd (packed=True) or <name>_axi.vhd (packed=False) into `outdir`."""
    wrapper = module_name(name) if packed else axi_module_name(name)
    path = os.path.join(outdir, wrapper + ".vhd")
    text = vhdl_block_text(gen, name, params, summary=summary, packed=packed)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    return path


def run_all(project, gens, names=None, lang="en"):
    """Run every listed block's generator in batch mode with its stored settings and store the
    result (the values the export builds in). Returns [errors]."""
    errors = []
    for name, gid, kind in rows(project, gens):
        if names is not None and name not in names:
            continue
        gen = gens.get(gid)
        if gen is None:
            errors.append(tr("{0}: generator '{1}' not found").format(name, gid))
            continue
        try:
            store(project, name, gid, run_batch(gen, request(project, name, gen), lang=lang), free=(kind == "block"))
        except (GeneratorError, OSError, ValueError) as exc:
            errors.append(str(exc))
    return errors


def generate_all(project, gens, outdir, names=None, lang="en"):
    """Run every listed block's generator in batch mode with its stored settings (defaults when it
    has none), store the result and write <name>_pk.v. Returns ([paths], [errors])."""
    paths, errors = [], []
    for name, gid, kind in rows(project, gens):
        if names is not None and name not in names:
            continue
        gen = gens.get(gid)
        if gen is None:
            errors.append(tr("{0}: generator '{1}' not found").format(name, gid))
            continue
        try:
            res = run_batch(gen, request(project, name, gen), lang=lang)
            e = store(project, name, gid, res, free=(kind == "block"))
            if gen.wrap:
                paths.append(write_block(gen, name, e["params"], outdir, e.get("summary", "")))
        except (GeneratorError, OSError, ValueError) as exc:
            errors.append(str(exc))
    return paths, errors
