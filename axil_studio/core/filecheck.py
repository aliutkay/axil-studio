"""Checks of what is read from a file, before the tools use it.

A project, library or register spec file that was edited by hand or damaged must not get into the
tools half-read: a value of the wrong type would fail again on every redraw, and a bit field with a
huge position or width would make a mask of millions of bits (the program stops answering). The
readers call guard() around their parsing and the check functions after it; whatever does not fit
becomes one ValueError that names the place in the file."""

from axil_studio.i18n import tr

U32 = 0xFFFFFFFF


class FileError(ValueError):
    pass


def guard(what, parse):
    """Run parse(); a value of the wrong shape (TypeError, KeyError, …) becomes a FileError."""
    try:
        return parse()
    except FileError:
        raise
    except (TypeError, KeyError, AttributeError, IndexError, OverflowError, ValueError) as exc:
        detail = tr("missing entry {0}").format(exc) if isinstance(exc, KeyError) else str(exc)
        raise FileError(tr("Not a valid {0}: {1}").format(what, detail)) from exc


def fail(where, text):
    raise FileError(f"{where}: {text}")


def text(v, where, empty=True):
    if not isinstance(v, str):
        fail(where, tr("text expected"))
    if not empty and not v.strip():
        fail(where, tr("cannot be empty"))
    return v


def number(v, where, lo=0, hi=U32):
    if isinstance(v, bool) or not isinstance(v, int):
        fail(where, tr("number expected"))
    if not lo <= v <= hi:
        fail(where, tr("{0} is outside {1}…{2}").format(v, lo, hi))
    return v


def mapping(v, where, none=True):
    if v is None and none:
        return {}
    if not isinstance(v, dict):
        fail(where, tr("object expected"))
    return v


def items(v, where):
    if not isinstance(v, list):
        fail(where, tr("list expected"))
    return v


def bits(lsb, width, where, regwidth=32):
    """A bit field inside a register of regwidth bits (32, or a SystemRDL wide register)."""
    lsb, width = (int(v) if isinstance(v, str) and v.strip().isdigit() else v for v in (lsb, width))
    number(lsb, where + ".lsb", 0, regwidth - 1)
    number(width, where + ".width", 1, regwidth)
    if lsb + width > regwidth:
        fail(where, tr("bits {0}…{1} do not fit in {2} bits").format(lsb, lsb + width - 1, regwidth))


def check_field(f, where):
    text(f.name, where + ".name", False)
    bits(f.lsb, f.width, where)
    for k, name in (("kind", f.kind), ("desc", f.desc), ("fmt", f.fmt)):
        text(name, f"{where}.{k}")
    for j, e in enumerate(f.values):
        number(e.value, f"{where}.values[{j}]")
        text(e.read, f"{where}.values[{j}].read")
        text(e.write, f"{where}.values[{j}].write")


def check_ip(ip, where, base_dir=""):
    text(ip.name, where + ".name", False)
    for k in ("desc", "source", "version", "panel", "hdl_gen"):
        text(getattr(ip, k), f"{where}.{k}")
    for i, s in enumerate(items(ip.sources, where + ".sources")):
        text(s, f"{where}.sources[{i}]")
    for i, r in enumerate(items(ip.registers, where + ".registers")):
        w = f"{where}.registers[{i}]"
        text(r.name, w + ".name", False)
        number(r.offset, w + ".offset")
        number(r.reset, w + ".reset")
        text(r.access, w + ".access")
        text(r.desc, w + ".desc")
        for j, f in enumerate(items(r.fields, w + ".fields")):
            check_field(f, f"{w}.fields[{j}]")
    if ip.regspec is not None:
        check_regspec(ip.regspec, where + ".regspec", base_dir=base_dir)


def check_regspec(d, where, base_dir=""):
    """A register spec (dict) as the Register Map Editor and the HDL Generator read it."""
    from .axilgen import ModuleSpec
    from . import ipwrap as W
    from . import regtemplate as T
    mapping(d, where, none=False)
    if W.is_ip_definition(d):
        def _elaborate():
            names, _ = W.resolve(d)
            pnames = {p["name"] for p in T.parameters(d)}
            pvals = {k: v for k, v in names.items() if k in pnames}
            extra = {k: v for k, v in names.items() if k not in pnames}
            if d.get("blocks") or W._has_mirror(d):
                try:
                    return W.compose(d, names, base_dir)
                except W.SpecError as exc:
                    if "not found" not in str(exc).lower():
                        raise
            return T.elaborate_dict(d, pvals, extra=extra)[0]
        plain = guard(tr("register spec"), _elaborate)
    else:
        plain = d
    spec = guard(tr("register spec"), lambda: ModuleSpec.from_dict(plain))
    text(spec.module, where + ".module")
    for i, r in enumerate(spec.registers):
        w = f"{where}.registers[{i}]"
        text(r.name, w + ".name", False)
        number(r.offset, w + ".offset")
        text(r.desc, w + ".desc")
        for j, f in enumerate(r.fields):
            fw = f"{w}.fields[{j}]"
            text(f.name, fw + ".name", False)
            bits(f.lsb, f.width, fw, r.regwidth)
            number(f.reset, fw + ".reset", 0, (1 << r.regwidth) - 1)
            text(f.kind, fw + ".kind")
            text(f.desc, fw + ".desc")
    return spec


def _xbar(d, where):
    d = mapping(d, where)
    if "module" in d:
        text(d["module"], where + ".module")
    if "style" in d:
        text(d["style"], where + ".style")
    if "connect" in d:
        text(d["connect"], where + ".connect")
    return d


def check_instance(inst, where):
    text(inst.name, where + ".name", False)
    text(inst.ip, where + ".ip")
    number(inst.base, where + ".base")
    number(inst.window, where + ".window", 0, 1 << 32)
    number(inst.span, where + ".span", 0, 1 << 32)
    number(inst.self_window, where + ".self_window", 0, 1 << 32)
    text(inst.kind, where + ".type")
    if inst.bridge:
        x = _xbar(inst.xbar, where + ".xbar")
        for i, m in enumerate(items(x.get("masters", []), where + ".xbar.masters")):
            text(m, f"{where}.xbar.masters[{i}]", False)
        for k, v in mapping(inst.seq, where + ".seq").items():
            number(int(v) if isinstance(v, str) and v.isdigit() else v, f"{where}.seq.{k}")
        for j, c in enumerate(inst.children):
            check_instance(c, f"{where}.children[{j}]")


def check_project(p, base_dir=""):
    import os
    if not base_dir and getattr(p, "path", None):
        base_dir = os.path.dirname(os.path.abspath(p.path))
    text(p.name, "name")
    text(p.generator, "generator")
    for i, ip in enumerate(items(p.ips, "ips")):
        check_ip(ip, f"ips[{i}]", base_dir=base_dir)
    for i, inst in enumerate(items(p.instances, "instances")):
        check_instance(inst, f"instances[{i}]")
    x = _xbar(p.interconnect, "interconnect")
    for i, m in enumerate(items(x.get("masters", []), "interconnect.masters")):
        text(mapping(m, f"interconnect.masters[{i}]", none=False).get("name", "master"),
             f"interconnect.masters[{i}].name", False)
    mapping(p.address_map, "address_map")          # a bad start / window falls back to the default
    mapping(p.debug, "debug")
    mapping(p.hdl_gen, "hdl_gen")
    for i, lib in enumerate(items(p.libraries, "libraries")):
        text(lib, f"libraries[{i}]")
