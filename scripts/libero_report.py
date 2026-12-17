#!/usr/bin/env python3
"""Run Microchip Libero SoC / Synplify Pro synthesis reports for V8 verification.

Compares Verilog gold and VHDL-93 gate implementations across named parameter sets
on Microchip PolarFire (MPF100T FCG484 STD) without modifying any HDL source.
Supports running the built-in blocks (`uart`, `gpio`, `addrdecode`, `skidbuffer`,
or `all`) as well as custom designs via `--top` / `--verilog` / `--vhdl` / `--params-json`.

Also provides `parse_srr` and `parse_report_log` for offline verification in
`tests/test_libero_report.py` (no Libero installation required to parse logs).
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

DEFAULT_LIBERO = r"C:\Microchip\Libero_SoC_2026.1\Libero_SoC\Designer\bin\libero.exe"
DEFAULT_SCRATCH = r"C:\Users\aliutkay\axil-wt\v8-libero-scratch"
DEFAULT_DEVICE = "PolarFire MPF100T FCG484 STD"
DEFAULT_TIMEOUT = 900
BLOWUP = 1.5

PARAM_METHOD = (
    "configure_tool SYNTHESIZE SYNPLIFY_OPTIONS set_option -hdl_param -set "
    "(VHDL_93 via project_settings -vhdl_mode {VHDL_93})"
)

RESOURCE_KEYS = ("LUT4", "DFF", "ARI1", "RAM", "MACC")


class LicenceError(RuntimeError):
    """Raised immediately if Libero reports a licence checkout error."""


def B(val):
    """Boolean generic/parameter spec."""
    b = bool(val)
    return ("bool", b, "true" if b else "false", "1" if b else "0")


def N(val):
    """Integer/natural/positive generic/parameter spec."""
    n = int(val)
    return ("int", n, str(n), str(n))


def U(val, vhdl_width, verilog_width=None):
    """Bit-vector generic/parameter spec for Synplify `-hdl_param -set`."""
    vw = int(vhdl_width)
    gw = vw if verilog_width is None else int(verilog_width)
    v_vhdl = int(val) & ((1 << vw) - 1)
    v_vlog = int(val) & ((1 << gw) - 1)
    if vw % 4 == 0:
        vhdl_lit = f'x"{v_vhdl:0{vw // 4}x}"'
    else:
        vhdl_lit = f'b"{v_vhdl:0{vw}b}"'
    vlog_lit = f"{gw}'h{v_vlog:0{(gw + 3) // 4}x}"
    return ("vec", int(val), vhdl_lit, vlog_lit)


def pack_vec(entries, aw):
    """Pack `entries` of `aw`-bit integers (index 0 in LSBs) into one integer."""
    mask = (1 << aw) - 1
    out = 0
    for idx, val in enumerate(entries):
        out |= (int(val) & mask) << (idx * aw)
    return out


def _repo(*parts):
    return os.path.join(ROOT, *parts)


BLOCKS = {
    "uart": {
        "top": "axiluart_phy",
        "log": _repo("ips", "uart", "vhdl", "reports", "libero.log"),
        "verilog": [
            _repo("hdl", "v2005", "common", "skidbuffer.v"),
            _repo("hdl", "v2005", "wbuart32", "ufifo.v"),
            _repo("hdl", "v2005", "wbuart32", "rxuart.v"),
            _repo("ips", "uart", "hdl", "txuart_v2.v"),
            _repo("ips", "uart", "hdl", "axiluart_v2.v"),
            _repo("ips", "uart", "hdl", "uart_phy_adapter.v"),
            _repo("ips", "uart", "hdl", "axiluart_phy.v"),
        ],
        "vhdl": [
            _repo("hdl", "vhdl", "common", "skidbuffer.vhd"),
            _repo("ips", "uart", "vhdl", "ufifo.vhd"),
            _repo("ips", "uart", "vhdl", "rxuart.vhd"),
            _repo("ips", "uart", "vhdl", "txuart_v2.vhd"),
            _repo("ips", "uart", "vhdl", "axiluart_v2.vhd"),
            _repo("ips", "uart", "vhdl", "uart_phy_adapter.vhd"),
            _repo("ips", "uart", "vhdl", "axiluart_phy.vhd"),
        ],
        "sets": [
            ("defaults", {}),
            (
                "lgflen5_flow",
                {
                    "INITIAL_SETUP": U(0x4000_0010, 31),
                    "LGFLEN": N(5),
                    "HAS_FLOW": B(1),
                    "DEF_CTRL": U(0x8000_00CF, 32),
                    "DEF_TIMING": U(0x0001_0002, 32),
                },
            ),
            (
                "rx_only_lgflen2",
                {
                    "INITIAL_SETUP": U(0x3700_0008, 31),
                    "LGFLEN": N(2),
                    "HAS_TX": B(0),
                    "HAS_DE": B(0),
                    "HAS_RE": B(0),
                    "DEF_CTRL": U(0x0000_00FF, 32),
                    "DEF_TIMING": U(0, 32),
                },
            ),
            (
                "tx_only_lgflen6_flow",
                {
                    "LGFLEN": N(6),
                    "HAS_RX": B(0),
                    "HAS_FLOW": B(1),
                    "DEF_CTRL": U(0x0000_0046, 32),
                },
            ),
        ],
    },
    "gpio": {
        "top": "axilgpio",
        "log": _repo("ips", "axilgpio", "vhdl", "reports", "libero.log"),
        "note": (
            "NOUT=32, NIN=32 probed separately: Verilog axilgpio.v:467 fails Synplify "
            "(@E: CS101 Index 32 is out of range for variable wstrb_mask on wstrb_mask[31:NIN]); "
            "VHDL axilgpio.vhd succeeds (LUT4=385, DFF=272, ARI1=42, errors=0)."
        ),
        "verilog": [
            _repo("hdl", "v2005", "common", "skidbuffer.v"),
            _repo("ips", "axilgpio", "hdl", "axilgpio.v"),
        ],
        "vhdl": [
            _repo("hdl", "vhdl", "common", "skidbuffer.vhd"),
            _repo("ips", "axilgpio", "vhdl", "axilgpio.vhd"),
        ],
        "sets": [
            ("defaults", {}),
            (
                "nout17_nin20_noskid_lp",
                {
                    "NOUT": N(17),
                    "NIN": N(20),
                    "OPT_SKIDBUFFER": B(0),
                    "OPT_LOWPOWER": B(1),
                    "C_AXI_ADDR_WIDTH": N(8),
                    "DEFAULT_OUTPUT": U(0x1_2345, 32, 17),
                },
            ),
            (
                "nout8_nin0",
                {
                    "NOUT": N(8),
                    "NIN": N(0),
                    "DEFAULT_OUTPUT": U(0x5A, 32, 8),
                },
            ),
            (
                "nout12_nin9_lp",
                {
                    "NOUT": N(12),
                    "NIN": N(9),
                    "OPT_LOWPOWER": B(1),
                    "DEFAULT_OUTPUT": U(0x0F0, 32, 12),
                },
            ),
        ],
    },
    "addrdecode": {
        "top": "addrdecode",
        "log": _repo("hdl", "vhdl", "interconnect", "reports", "libero_addrdecode.log"),
        "verilog": [
            _repo("hdl", "v2005", "interconnect", "addrdecode.v"),
        ],
        "vhdl": [
            _repo("hdl", "vhdl", "interconnect", "addrdecode.vhd"),
        ],
        "sets": [
            ("defaults", {}),
            (
                "xbar_reg_8s",
                {
                    "NS": N(8),
                    "AW": N(32),
                    "DW": N(3),
                    "OPT_REGISTERED": B(1),
                    "OPT_LOWPOWER": B(0),
                },
            ),
            (
                "reg_lp_4s_partial",
                {
                    "NS": N(4),
                    "AW": N(16),
                    "DW": N(8),
                    "SLAVE_ADDR": U(pack_vec([0x0000, 0x4000, 0x8000, 0xC000], 16), 2048, 64),
                    "SLAVE_MASK": U(pack_vec([0xF000] * 4, 16), 2048, 64),
                    "ACCESS_ALLOWED": U(0b1011, 64, 4),
                    "OPT_REGISTERED": B(1),
                    "OPT_LOWPOWER": B(1),
                },
            ),
            (
                "wide_16s_32b_reg_lp",
                {
                    "NS": N(16),
                    "AW": N(32),
                    "DW": N(3),
                    "SLAVE_ADDR": U(
                        pack_vec([0x03000000 + i * 0x00010000 for i in range(16)], 32), 2048, 512
                    ),
                    "SLAVE_MASK": U(pack_vec([0xFFFF0000] * 16, 32), 2048, 512),
                    "ACCESS_ALLOWED": U(0xFFFE, 64, 16),
                    "OPT_REGISTERED": B(1),
                    "OPT_LOWPOWER": B(1),
                },
            ),
        ],
    },
    "skidbuffer": {
        "top": "skidbuffer",
        "log": _repo("ips", "uart", "vhdl", "reports", "libero_skidbuffer.log"),
        "verilog": [
            _repo("hdl", "v2005", "common", "skidbuffer.v"),
        ],
        "vhdl": [
            _repo("hdl", "vhdl", "common", "skidbuffer.vhd"),
        ],
        "sets": [
            ("defaults", {}),
            (
                "no_outreg",
                {
                    "DW": N(8),
                    "OPT_OUTREG": B(0),
                    "OPT_LOWPOWER": B(0),
                },
            ),
            (
                "lowpower",
                {
                    "DW": N(8),
                    "OPT_OUTREG": B(1),
                    "OPT_LOWPOWER": B(1),
                },
            ),
        ],
    },
}


def get_libero_env():
    """Return environment dict with read-only HKCU fallback for Microchip licence vars."""
    env = os.environ.copy()
    if sys.platform == "win32":
        try:
            import winreg  # stdlib on Windows only
        except ImportError:
            return env
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as key:
                for name in ("LM_LICENSE_FILE", "SNPSLMD_LICENSE_FILE"):
                    if not env.get(name):
                        try:
                            val, _ = winreg.QueryValueEx(key, name)
                            if val:
                                env[name] = str(val)
                        except FileNotFoundError:
                            pass
        except OSError:
            pass
    return env


def _tcl_path(path):
    return os.path.abspath(path).replace("\\", "/")


def generate_tcl(prj_dir, top, lang, sources, params):
    """Generate a Libero SoC batch Tcl script for PolarFire MPF100T FCG484 STD synthesis."""
    hdl_lang = "VHDL" if lang == "vhdl" else "VERILOG"
    lines = [
        (
            f"new_project -location {{{_tcl_path(prj_dir)}}} -name {{synth}} "
            "-project_description {} -block_mode 0 -standalone_peripheral_initialization 0 "
            "-instantiate_in_smartdesign 1 -ondemand_build_dh 1 -use_relative_path 0 "
            f"-linked_files_root_dir_env {{}} -hdl {{{hdl_lang}}} "
            "-family {PolarFire} -die {MPF100T} -package {FCG484} -speed {STD} "
            "-die_voltage {1.0} -part_range {IND} "
            "-adv_options {IO_DEFT_STD:LVCMOS 1.8V} -adv_options {RESTRICTPROBEPINS:1} "
            "-adv_options {RESTRICTSPIPINS:0} -adv_options {SYSTEM_CONTROLLER_SUSPEND_MODE:0} "
            "-adv_options {TEMPR:IND} -adv_options {VCCI_1.2_VOLTR:IND} "
            "-adv_options {VCCI_1.5_VOLTR:IND} -adv_options {VCCI_1.8_VOLTR:IND} "
            "-adv_options {VCCI_2.5_VOLTR:IND} -adv_options {VCCI_3.3_VOLTR:IND} "
            "-adv_options {VOLTR:IND}"
        )
    ]
    if lang == "vhdl":
        lines.append("project_settings -vhdl_mode {VHDL_93}")
    for src in sources:
        lines.append(f"import_files -convert_EDN_to_HDL 0 -hdl_source {{{_tcl_path(src)}}}")
    lines.append("build_design_hierarchy")
    lines.append(f"set_root -module {{{top}::work}}")

    if params:
        idx = 2 if lang == "vhdl" else 3
        opt_lines = [f"set_option -hdl_param -set {k} {v[idx]}" for k, v in params.items()]
        joined = "\n".join(opt_lines)
        lines.append(f"configure_tool -name {{SYNTHESIZE}} -params {{SYNPLIFY_OPTIONS:{joined}}}")

    lines.append("run_tool -name {SYNTHESIZE}")
    lines.append("save_project")
    return "\n".join(lines) + "\n"


def _compact_param_val(val):
    """Shorten huge 2048-bit hex literals for log readability while keeping width and active bits."""
    s = val.strip()
    m = re.fullmatch(r'x"([0-9a-fA-F]+)"', s)
    if m and len(m.group(1)) > 16:
        digits = m.group(1).lower()
        bits = len(digits) * 4
        stripped = digits.lstrip("0") or "0"
        if len(stripped) < len(digits):
            return f"{bits}'h...{stripped}"
        return f"{bits}'h{digits}"
    m = re.fullmatch(r"(\d+)'h([0-9a-fA-F]+)", s)
    if m and len(m.group(2)) > 16:
        bits = int(m.group(1))
        digits = m.group(2).lower()
        stripped = digits.lstrip("0") or "0"
        if len(stripped) < len(digits):
            return f"{bits}'h...{stripped}"
        return f"{bits}'h{digits}"
    return s


def parse_srr(srr_text, top, batch_log_text="", returncode=0):
    """Parse a Synplify Pro `.srr` synthesis report into resource, error, warning, and generic dicts."""
    synplify_ver = ""
    m_build = re.search(r"^#Build:\s*(.+?)\s*$", srr_text, re.M)
    if m_build:
        synplify_ver = m_build.group(1).strip()

    libero_ver = ""
    m_lib = re.search(r"^Software Version:\s*(.+?)\s*$", batch_log_text, re.M)
    if m_lib:
        libero_ver = m_lib.group(1).strip()

    # Extract confirmed generic/parameter overrides printed by Synplify compiler.
    generics = {}
    for m in re.finditer(
        r"^@N:\s*Setting default value for (?:generic|parameter)\s+(\S+)\s+to\s+(.*?);?\s*$",
        srr_text,
        re.M,
    ):
        name = m.group(1)
        if name not in generics:
            generics[name] = _compact_param_val(m.group(2))

    # Errors and warnings across the entire .srr report.
    error_lines = [ln.strip() for ln in srr_text.splitlines() if ln.lstrip().startswith("@E:")]
    warn_lines = [ln.strip() for ln in srr_text.splitlines() if ln.lstrip().startswith("@W:")]
    design_warn_lines = [
        ln for ln in warn_lines if not ("syn_comps.v" in ln.lower() and "@W: CG100" in ln)
    ]

    # Isolate the Resource Usage Report section so Interface Logic lines are never double-counted.
    section = ""
    m_res = re.search(
        rf"Resource Usage Report for\s+{re.escape(top)}\b(.*?)(?:Extra resources required for RAM|Mapper successful!|At Mapper Exit|\Z)",
        srr_text,
        re.S | re.I,
    )
    if not m_res:
        m_res = re.search(
            r"Resource Usage Report for\s+\S+(.*?)(?:Extra resources required for RAM|Mapper successful!|At Mapper Exit|\Z)",
            srr_text,
            re.S | re.I,
        )
    if m_res:
        section = m_res.group(1)

    lut4 = 0
    for _, cnt in re.findall(r"^\s*(CFG[1-4])\s+(\d+)\s+uses?\b", section, re.M):
        lut4 += int(cnt)

    m_tot_ari = re.search(r"^\s*Total\s+ARI1\s+(\d+)\s+uses?\b", section, re.M)
    if m_tot_ari:
        ari1 = int(m_tot_ari.group(1))
    else:
        ari1 = sum(int(c) for c in re.findall(r"^\s*ARI1\s+(\d+)\s+uses?\b", section, re.M))

    dff = sum(int(c) for c in re.findall(r"^\s*SLE\s+(\d+)\s+uses?\b", section, re.M))

    ram_detail = {}
    for rtype, cnt in re.findall(r"Total\s+Block\s+RAMs\s*\(([^)]+)\)\s*:\s*(\d+)\s+of\b", section):
        n = int(cnt)
        if n > 0:
            ram_detail[rtype.strip()] = ram_detail.get(rtype.strip(), 0) + n
    if not ram_detail:
        for rtype, cnt in re.findall(
            r"^\s*(RAM\w+|uSRAM\w*|LSRAM\w*)\s+(\d+)\s+uses?\b", section, re.M
        ):
            n = int(cnt)
            if n > 0:
                ram_detail[rtype] = ram_detail.get(rtype, 0) + n
    ram = sum(ram_detail.values())

    m_dsp = re.search(r"^\s*DSP\s+Blocks\s*:\s*(\d+)\s+of\b", section, re.M)
    if m_dsp:
        macc = int(m_dsp.group(1))
    else:
        macc = sum(int(c) for c in re.findall(r"^\s*MACC\w*\s+(\d+)\s+uses?\b", section, re.M))

    mapper_ok = "Mapper successful!" in srr_text
    errors = len(error_lines)
    if (returncode != 0 or not mapper_ok) and errors == 0:
        errors = 1

    error_msg = ""
    if errors > 0:
        if error_lines:
            error_msg = error_lines[0]
        else:
            for ln in batch_log_text.splitlines():
                if ln.strip().startswith("Error:"):
                    error_msg = ln.strip()
                    break
            if not error_msg:
                error_msg = f"Synthesis failed (returncode={returncode})"

    return {
        "ok": errors == 0 and mapper_ok and returncode == 0 and bool(section),
        "libero_version": libero_ver,
        "synplify_version": synplify_ver,
        "LUT4": lut4,
        "DFF": dff,
        "ARI1": ari1,
        "RAM": ram,
        "MACC": macc,
        "errors": errors,
        "warnings": len(warn_lines),
        "design_warnings": len(design_warn_lines),
        "ram_detail": ram_detail,
        "generics": generics,
        "error_msg": error_msg,
        "design_warning_lines": design_warn_lines,
    }


def _find_srr(prj_dir, top):
    direct = os.path.join(prj_dir, "synthesis", f"{top}.srr")
    if os.path.isfile(direct):
        return direct
    synth_dir = os.path.join(prj_dir, "synthesis")
    if os.path.isdir(synth_dir):
        for fn in sorted(os.listdir(synth_dir)):
            if fn.endswith(".srr"):
                return os.path.join(synth_dir, fn)
    return None


def _check_licence_error(text):
    low = text.lower()
    if "license checkout error" in low or "cannot locate license file" in low or "no license" in low:
        return True
    return False


def run_libero_case(
    block_name,
    top,
    set_name,
    lang,
    sources,
    params,
    *,
    scratch_dir=DEFAULT_SCRATCH,
    libero_exe=DEFAULT_LIBERO,
    timeout=DEFAULT_TIMEOUT,
):
    """Run one Libero synthesis case in the foreground and return the parsed result dict."""
    run_dir = os.path.join(scratch_dir, f"v8_{block_name}_{set_name}_{lang}")
    prj_dir = os.path.join(run_dir, "prj")
    if os.path.exists(run_dir):
        shutil.rmtree(run_dir)
    os.makedirs(run_dir, exist_ok=True)

    tcl_path = os.path.join(run_dir, "run.tcl")
    log_path = os.path.join(run_dir, "run.log")
    with open(tcl_path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(generate_tcl(prj_dir, top, lang, sources, params))

    proc = subprocess.run(
        [libero_exe, f"SCRIPT:{tcl_path}", f"LOGFILE:{log_path}"],
        env=get_libero_env(),
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    batch_log = ""
    if os.path.isfile(log_path):
        with open(log_path, encoding="utf-8", errors="replace") as fh:
            batch_log = fh.read()
    combined_out = "\n".join((proc.stdout or "", proc.stderr or "", batch_log))
    if _check_licence_error(combined_out):
        raise LicenceError(combined_out.strip() or "Libero licence checkout error")

    srr_path = _find_srr(prj_dir, top)
    srr_text = ""
    if srr_path and os.path.isfile(srr_path):
        with open(srr_path, encoding="utf-8", errors="replace") as fh:
            srr_text = fh.read()
    if _check_licence_error(srr_text):
        raise LicenceError(srr_text[:2000])

    parsed = parse_srr(srr_text, top, batch_log_text=combined_out, returncode=proc.returncode)
    parsed["block"] = top
    parsed["set"] = set_name
    parsed["lang"] = lang
    return parsed


def format_generics_summary(generics_dict):
    if not generics_dict:
        return "defaults"
    return ",".join(f"{k}={v}" for k, v in generics_dict.items())


def format_log_line(res):
    status = "OK" if res["ok"] else "FAIL"
    ram_detail = (
        ",".join(f"{k}:{v}" for k, v in sorted(res["ram_detail"].items()))
        if res.get("ram_detail")
        else "none"
    )
    gen_str = format_generics_summary(res.get("generics") or {})
    parts = [
        status,
        f"block={res['block']}",
        f"set={res['set']}",
        f"lang={res['lang']}",
        f"LUT4={res['LUT4']}",
        f"DFF={res['DFF']}",
        f"ARI1={res['ARI1']}",
        f"RAM={res['RAM']}",
        f"MACC={res['MACC']}",
        f"errors={res['errors']}",
        f"warnings={res['warnings']}",
        f"design_warnings={res['design_warnings']}",
        f"ram_detail={ram_detail}",
        f"generics={gen_str}",
    ]
    if not res["ok"] and res.get("error_msg"):
        clean_err = " ".join(res["error_msg"].replace("|", "/").split())
        parts.append(f"error_msg={clean_err}")
    return " | ".join(parts)


def parse_report_log(log_path):
    """Parse a committed `libero*.log` evidence file into `{"headers": {...}, "runs": [...]}`."""
    headers = {}
    runs = []
    with open(log_path, encoding="utf-8") as fh:
        for lineno, raw in enumerate(fh, start=1):
            line = raw.strip()
            if not line:
                continue
            if line.startswith("#"):
                m = re.match(r"^#\s*([A-Za-z0-9_]+)\s*:\s*(.+)$", line)
                if m:
                    headers[m.group(1)] = m.group(2).strip()
                continue
            fields = [part.strip() for part in line.split(" | ")]
            if not fields or fields[0] not in ("OK", "FAIL"):
                raise ValueError(f"{log_path}:{lineno}: malformed log line: {line!r}")
            entry = {"status": fields[0], "ok": fields[0] == "OK"}
            for field in fields[1:]:
                if "=" not in field:
                    raise ValueError(f"{log_path}:{lineno}: missing '=' in field {field!r}")
                k, v = field.split("=", 1)
                if k in ("LUT4", "DFF", "ARI1", "RAM", "MACC", "errors", "warnings", "design_warnings"):
                    entry[k] = int(v)
                else:
                    entry[k] = v
            runs.append(entry)
    return {"headers": headers, "runs": runs}


def _write_header(fh, top, libero_ver, synplify_ver, note=None):
    fh.write("# Libero V8 synthesis report\n")
    fh.write(f"# block: {top}\n")
    fh.write(f"# libero_version: {libero_ver or 'unknown'}\n")
    fh.write(f"# synplify_version: {synplify_ver or 'unknown'}\n")
    fh.write(f"# device: {DEFAULT_DEVICE}\n")
    fh.write(f"# param_method: {PARAM_METHOD}\n")
    if note:
        fh.write(f"# note: {note}\n")


def run_block(
    block_name,
    cfg,
    *,
    sets_filter=None,
    langs=("verilog", "vhdl"),
    log_path=None,
    scratch_dir=DEFAULT_SCRATCH,
    libero_exe=DEFAULT_LIBERO,
    timeout=DEFAULT_TIMEOUT,
    resume=False,
):
    """Run synthesis for one block across selected parameter sets and languages, writing log."""
    out_log = log_path or cfg["log"]
    os.makedirs(os.path.dirname(os.path.abspath(out_log)), exist_ok=True)

    done = set()
    existing_headers = {}
    if resume and os.path.isfile(out_log):
        parsed_log = parse_report_log(out_log)
        existing_headers = parsed_log["headers"]
        for r in parsed_log["runs"]:
            if r["ok"]:
                done.add((r["set"], r["lang"]))

    selected_sets = [
        (sname, params)
        for sname, params in cfg["sets"]
        if not sets_filter or sname in sets_filter
    ]
    if not selected_sets:
        raise ValueError(f"No matching parameter sets for block {block_name!r}: {sets_filter}")

    header_written = resume and os.path.isfile(out_log) and bool(existing_headers)
    mode = "a" if header_written else "w"
    results = []

    with open(out_log, mode, encoding="utf-8", newline="\n") as fh:
        for sname, params in selected_sets:
            for lang in langs:
                if (sname, lang) in done:
                    print(f"[SKIP] {cfg['top']} | {sname} | {lang} (already OK)", flush=True)
                    continue
                res = run_libero_case(
                    block_name,
                    cfg["top"],
                    sname,
                    lang,
                    cfg[lang],
                    params,
                    scratch_dir=scratch_dir,
                    libero_exe=libero_exe,
                    timeout=timeout,
                )
                if not header_written:
                    _write_header(
                        fh,
                        cfg["top"],
                        res["libero_version"],
                        res["synplify_version"],
                        note=cfg.get("note"),
                    )
                    header_written = True
                line = format_log_line(res)
                fh.write(line + "\n")
                fh.flush()
                print(line, flush=True)
                results.append(res)
    return results


def _decode_custom_sets(json_path):
    with open(json_path, encoding="utf-8") as fh:
        raw = json.load(fh)
    out = []
    for item in raw:
        name = item["name"]
        params = {}
        for k, spec in item.get("params", {}).items():
            kind = spec[0]
            if kind == "bool":
                params[k] = B(spec[1])
            elif kind == "int":
                params[k] = N(spec[1])
            elif kind == "vec":
                params[k] = U(spec[1], spec[2], spec[3] if len(spec) > 3 else spec[2])
            else:
                raise ValueError(f"Unsupported param spec: {spec!r}")
        out.append((name, params))
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(description="Libero SoC / Synplify Pro V8 synthesis reporter.")
    parser.add_argument(
        "--block",
        choices=list(BLOCKS.keys()) + ["all"],
        default=None,
        help="Built-in block to run, or 'all'",
    )
    parser.add_argument("--set", dest="sets", action="append", default=[], help="Filter parameter set name")
    parser.add_argument("--lang", choices=("verilog", "vhdl", "both"), default="both")
    parser.add_argument("--scratch", default=DEFAULT_SCRATCH)
    parser.add_argument("--libero", default=DEFAULT_LIBERO)
    parser.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT)
    parser.add_argument("--log", default=None, help="Override output log path")
    parser.add_argument("--resume", action="store_true", help="Skip already-OK (set, lang) runs")
    # Custom block mode for future branches (e.g. reset-refactored UART):
    parser.add_argument("--top", default=None, help="Custom top entity/module name")
    parser.add_argument("--verilog", nargs="+", default=None, help="Custom Verilog source list")
    parser.add_argument("--vhdl", nargs="+", default=None, help="Custom VHDL source list")
    parser.add_argument("--params-json", default=None, help="JSON list of {name, params} for custom mode")

    args = parser.parse_args(argv)
    langs = ("verilog", "vhdl") if args.lang == "both" else (args.lang,)

    if args.top:
        if not args.log:
            parser.error("--log is required in custom --top mode")
        custom_cfg = {
            "top": args.top,
            "log": args.log,
            "verilog": args.verilog or [],
            "vhdl": args.vhdl or [],
            "sets": _decode_custom_sets(args.params_json) if args.params_json else [("defaults", {})],
        }
        if args.lang == "both" and (not custom_cfg["verilog"] or not custom_cfg["vhdl"]):
            parser.error("Provide both --verilog and --vhdl when --lang=both in custom mode")
        try:
            res = run_block(
                args.top,
                custom_cfg,
                sets_filter=set(args.sets) if args.sets else None,
                langs=langs,
                log_path=args.log,
                scratch_dir=args.scratch,
                libero_exe=args.libero,
                timeout=args.timeout,
                resume=args.resume,
            )
        except LicenceError as exc:
            print(f"LICENCE ERROR: {exc}", file=sys.stderr)
            return 2
        return 0 if all(r["ok"] for r in res) else 1

    if not args.block:
        parser.error("Specify --block <name|all> or --top <entity>")

    names = list(BLOCKS.keys()) if args.block == "all" else [args.block]
    if args.log and len(names) > 1:
        parser.error("--log cannot be combined with --block all")

    all_ok = True
    try:
        for bname in names:
            res = run_block(
                bname,
                BLOCKS[bname],
                sets_filter=set(args.sets) if args.sets else None,
                langs=langs,
                log_path=args.log,
                scratch_dir=args.scratch,
                libero_exe=args.libero,
                timeout=args.timeout,
                resume=args.resume,
            )
            if not all(r["ok"] for r in res):
                all_ok = False
    except LicenceError as exc:
        print(f"LICENCE ERROR: {exc}", file=sys.stderr)
        return 2
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
