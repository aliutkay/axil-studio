"""Source files of an IP: the HDL that does not change with the project (the IP's own RTL).

An IP lists them in `IPBlock.sources`, in compile order. A path is
  * "@studio/<path>": a file shipped with AXIL Studio (hdl/v2005/..., hdl/cmd_seq/...);
  * relative: to the file that holds the list (the IP library, or the project file);
  * absolute.
Paths move with their file: an IP copied from a library into a project, or a project saved
somewhere else, gets its relative paths re-based (rebase()).
"""

import os

from axil_studio import ROOT

STUDIO = "@studio/"

# HDL shipped with AXIL Studio that the generated files need (core/export.py)
XBAR_SOURCES = ["@studio/hdl/vhdl/common/skidbuffer.vhd", "@studio/hdl/vhdl/interconnect/addrdecode.vhd",
                "@studio/hdl/vhdl/interconnect/axilxbar.vhd"]
CMD_SEQ_SOURCES = ["@studio/hdl/vhdl/cmd_seq/cmd_seq_core.vhd",
                   "@studio/hdl/vhdl/cmd_seq/cmd_seq.vhd"]
SLAVE_SOURCES = ["@studio/hdl/vhdl/common/skidbuffer.vhd"]      # a generated slave with OPT_SKIDBUFFER
RESET_BRIDGE_SOURCE = "@studio/hdl/vhdl/common/reset_bridge.vhd"


def resolve(path, base_dir=""):
    """Absolute, normalised path of a source entry (`base_dir`: folder of the file holding it)."""
    p = str(path).strip().replace("\\", "/")
    if p.startswith(STUDIO):
        return os.path.normpath(os.path.join(ROOT, p[len(STUDIO):]))
    if os.path.isabs(p):
        return os.path.normpath(p)
    return os.path.normpath(os.path.join(base_dir or os.getcwd(), p))


def relative(abs_path, base_dir=""):
    """The entry to store for `abs_path` in a file in `base_dir`: @studio/ for AXIL Studio's own
    files, else relative to `base_dir` (absolute when there is none or on another drive)."""
    a = os.path.normpath(os.path.abspath(abs_path))
    root = os.path.normpath(ROOT)
    if os.path.normcase(a).startswith(os.path.normcase(root) + os.sep):
        return STUDIO + os.path.relpath(a, root).replace(os.sep, "/")
    if base_dir:
        try:
            return os.path.relpath(a, base_dir).replace(os.sep, "/")
        except ValueError:
            pass
    return a.replace(os.sep, "/")


def rebase(paths, from_dir, to_dir):
    """`paths` written for a file in `from_dir`, re-written for a file in `to_dir` ("" = absolute)."""
    out = []
    for p in paths or []:
        if str(p).startswith(STUDIO):
            out.append(p)
        elif not from_dir and not os.path.isabs(p):
            out.append(p)                       # nothing to re-base against
        else:
            out.append(relative(resolve(p, from_dir), to_dir))
    return out


def rebase_regspec(d, from_dir, to_dir):
    """Return a deep copy of IP definition `d` with all relative HDL/block/library paths
    re-based from `from_dir` to `to_dir`."""
    import copy
    if not isinstance(d, dict):
        return d
    out = copy.deepcopy(d)
    core = out.get("core")
    if isinstance(core, dict) and core.get("sources"):
        core["sources"] = rebase(core["sources"], from_dir, to_dir)
    for c in out.get("cores") or []:
        if isinstance(c, dict) and c.get("sources"):
            c["sources"] = rebase(c["sources"], from_dir, to_dir)
    for b in out.get("blocks") or []:
        if not isinstance(b, dict):
            continue
        if b.get("src"):
            b["src"] = rebase([b["src"]], from_dir, to_dir)[0]
        if b.get("library"):
            b["library"] = rebase([b["library"]], from_dir, to_dir)[0]
        if isinstance(b.get("def"), dict):
            b["def"] = rebase_regspec(b["def"], from_dir, to_dir)
    return out
