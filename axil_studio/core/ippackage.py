"""IP packages: one folder per IP made for AXIL Studio (UART PHY, GPIO, ARINC 429 …), opened in the
IP Library as a whole.

    <id>/
      axil-ip.json          the package manifest (this module)
      <id>.axlib.json       the IP library: register map, sources, generator / interface ids
      hdl/                  the IP's own HDL that does not change with the project
      generator/            axil-generator.json + its script (optional: IPs with parameters)
      interface/            axil-interface.json + its application (optional)
      docs/                 documentation (README, data sheet …)
      examples/             example projects, presets (optional)
      tests/                testbenches (optional)

Manifest:

    {"format": "axil-ip-package", "protocol": 1, "id": "axiluart_phy", "name": "UART PHY",
     "version": "1.0.0", "desc": "...", "library": "axiluart_phy.axlib.json"}

Every folder role can be moved with a key of the same name ("hdl": "vhdl/rtl", "interface": ".") for
a package whose repository has its own layout; "docs" may list several folders. Paths in the library are relative to the library
file (hdl/...), "@studio/..." names a file shipped with AXIL Studio (e.g. hdl/v2005/common/skidbuffer.v).

The packages that come with AXIL Studio are in <AXIL Studio>/ips; their generators and interfaces are
found there without opening them. No Qt here.
"""

import json
import os
from dataclasses import dataclass, field
from typing import Dict, List

from axil_studio import ROOT

MANIFEST = "axil-ip.json"
FORMAT = "axil-ip-package"
PROTOCOL = 1
BUILTIN_DIR = os.path.join(ROOT, "ips")
ROLES = ("hdl", "generator", "interface", "docs", "examples", "tests")
DOC_EXT = (".md", ".pdf", ".html", ".htm", ".txt", ".docx", ".xlsx")


class PackageError(ValueError):
    pass


@dataclass
class IPPackage:
    id: str
    name: str
    folder: str
    version: str = ""
    desc: object = ""
    library: str = ""                                   # path of the .axlib.json
    roles: Dict[str, str] = field(default_factory=dict)  # role -> absolute folder (only those that exist)
    doc_dirs: List[str] = field(default_factory=list)    # every docs folder ("docs" may name several)

    def text(self, lang="en"):
        d = self.desc
        if isinstance(d, dict):
            return d.get(lang) or d.get("en") or next(iter(d.values()), "")
        return str(d or "")

    def path(self, role):
        return self.roles.get(role, "")

    def docs(self):
        """[path] of the documents: the package's README, then those in the docs folders (two levels
        deep), READMEs first."""
        out = [os.path.join(self.folder, n) for n in sorted(os.listdir(self.folder))
               if n.lower().startswith("readme") and n.lower().endswith(DOC_EXT)]
        for folder in self.doc_dirs:
            found = []
            for base, dirs, files in os.walk(folder):
                if os.path.relpath(base, folder).count(os.sep) >= 1:
                    dirs[:] = []
                dirs[:] = [d for d in dirs if not d.startswith((".", "__"))]
                found += [os.path.join(base, n) for n in files if n.lower().endswith(DOC_EXT)]
            found.sort(key=lambda p: (not os.path.basename(p).lower().startswith("readme"), p.lower()))
            out += found
        return out

    def has_generator(self):
        return bool(self.path("generator")) and os.path.isfile(os.path.join(self.path("generator"),
                                                                            "axil-generator.json"))

    def has_interface(self):
        return bool(self.path("interface")) and os.path.isfile(os.path.join(self.path("interface"),
                                                                            "axil-interface.json"))


def find_manifest(path):
    """The manifest of a package given its folder, its manifest, or a file / folder inside it (up to
    three levels), else ""."""
    p = os.path.abspath(path)
    if os.path.basename(p) == MANIFEST and os.path.isfile(p):
        return p
    if os.path.isfile(p):
        p = os.path.dirname(p)
    for _ in range(4):
        m = os.path.join(p, MANIFEST)
        if os.path.isfile(m):
            return m
        up = os.path.dirname(p)
        if up == p:
            break
        p = up
    return ""


def load(path):
    """IPPackage of a package folder (or its manifest). Raises PackageError with a readable reason."""
    m = find_manifest(path)
    if not m:
        raise PackageError(f"{path}: no {MANIFEST} (not an IP package)")
    try:
        with open(m, encoding="utf-8") as fh:
            d = json.load(fh)
    except (OSError, ValueError) as exc:
        raise PackageError(f"{m}: {exc}") from exc
    if not isinstance(d, dict) or d.get("format") != FORMAT:
        raise PackageError(f"{m}: not an IP package manifest (format must be \"{FORMAT}\")")
    pid = str(d.get("id", "")).strip()
    if not pid:
        raise PackageError(f"{m}: 'id' is required")
    folder = os.path.dirname(m)
    lib = os.path.normpath(os.path.join(folder, str(d.get("library") or f"{pid}.axlib.json")))
    if not os.path.isfile(lib):
        raise PackageError(f"{m}: the library {os.path.relpath(lib, folder)} is missing")
    roles, doc_dirs = {}, []
    for role in ROLES:
        names = d.get(role) or role
        for name in (names if isinstance(names, list) else [names]):
            p = os.path.normpath(os.path.join(folder, str(name)))
            if os.path.isdir(p):
                roles.setdefault(role, p)
                if role == "docs":
                    doc_dirs.append(p)
    return IPPackage(pid, str(d.get("name") or pid), folder, str(d.get("version", "")), d.get("desc", ""), lib,
                     roles, doc_dirs)


def problems(pkg):
    """[text] of what does not fit the package layout (shown, not fatal)."""
    out = []
    if "hdl" not in pkg.roles:
        out.append("no hdl/ folder")
    if "docs" not in pkg.roles:
        out.append("no docs/ folder")
    g, i = pkg.path("generator"), pkg.path("interface")
    if g and not pkg.has_generator():
        out.append("generator/ has no axil-generator.json")
    if i and not pkg.has_interface():
        out.append("interface/ has no axil-interface.json")
    return out


def of_library(lib_path):
    """The package a library file belongs to (its manifest names it), else None."""
    m = find_manifest(os.path.dirname(os.path.abspath(lib_path))) if lib_path else ""
    if not m:
        return None
    try:
        pkg = load(m)
    except PackageError:
        return None
    same = os.path.normcase(os.path.abspath(pkg.library)) == os.path.normcase(os.path.abspath(lib_path))
    return pkg if same else None


def builtin():
    """[IPPackage] that come with AXIL Studio (<ROOT>/ips), by id."""
    out = []
    try:
        subs = sorted(e.path for e in os.scandir(BUILTIN_DIR) if e.is_dir() and not e.name.startswith((".", "__")))
    except OSError:
        return out
    for sub in subs:
        try:
            out.append(load(os.path.join(sub, MANIFEST)))
        except PackageError:
            continue
    return out


def create(folder, pid, name, version="1.0.0", desc=""):
    """A new, empty package folder: the manifest, an empty library and the standard folders."""
    from axil_studio.core.library import IPLibrary
    os.makedirs(folder, exist_ok=True)
    m = os.path.join(folder, MANIFEST)
    if os.path.exists(m):
        raise PackageError(f"{m} already exists")
    for role in ("hdl", "docs"):
        os.makedirs(os.path.join(folder, role), exist_ok=True)
    lib = os.path.join(folder, f"{pid}.axlib.json")
    if not os.path.exists(lib):
        IPLibrary(name, lib).save()
    with open(m, "w", encoding="utf-8") as fh:
        json.dump({"format": FORMAT, "protocol": PROTOCOL, "id": pid, "name": name, "version": version,
                   "desc": desc, "library": os.path.basename(lib)}, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    return load(m)


def layout_text():
    """The layout, for help texts."""
    return ("axil-ip.json, <id>.axlib.json, hdl/, generator/ (axil-generator.json), "
            "interface/ (axil-interface.json), docs/, examples/, tests/")
