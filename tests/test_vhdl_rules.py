"""Static VHDL-93 coding rules check (ROADMAP_VHDL.md section 3 row V4, step 0.5).

Pure-Python checks run on every OS (including Windows without GHDL on PATH) across
all ``.vhd`` files under ``ips/``, ``hdl/vhdl/``, and ``docs/reset_templates/reset_bridge.vhd``:
  a) 7-bit ASCII only across the whole file, comments included;
  b) no ``:=`` initial value on any synthesised ``signal`` declaration (RST-07);
  c) in clocked processes using ``if <rst> = '0' then ... elsif rising_edge(...)``,
     the async reset condition tests only the reset signal (RST-13);
  d) no VHDL-2008 constructs listed in ``docs/VHDL_CODING_RULES.md`` section 2.1
     (``process (all)``, ``?=``/``??``/``?:`` operators, conditional or selected
     assignments inside a ``process``, reading ``out`` ports inside an architecture);
  e) optional strict VHDL-93 analysis via ``ghdl -a --std=93 -Wall`` when ``ghdl``
     is available on ``PATH``.
"""

from pathlib import Path
import re
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCAN_DIRS = (ROOT / "ips", ROOT / "hdl" / "vhdl")
EXTRA_FILES = (ROOT / "docs" / "reset_templates" / "reset_bridge.vhd",)

# 1:1 translations keep the synchronous reset and initial values of the Verilog. The UART ones in
# ips/uart/vhdl/ref/ stay that way for good: they are the V3 gold of the reset-refactored files
# and are not exported.
_UART_REF_REASON = "1:1 UART VHDL (V3 gold, not exported) keeps synchronous reset and initial values"
_GPIO_REF_REASON = "1:1 GPIO VHDL (V3 gold, not exported) keeps synchronous reset and initial values"
_INTERCONNECT_REF_REASON = "1:1 interconnect VHDL (V3 gold, not exported) keeps synchronous reset and initial values"
# Note: hdl/vhdl/interconnect/ref/axilxbar.vhd has no signal initial values or async reset branches,
# so it already passes the static rules (listing it here would XPASS).
_CMD_SEQ_REASON = "1:1 cmd_seq VHDL uses synchronous reset and signal initial values until its reset step"
# Note: hdl/vhdl/cmd_seq/cmd_seq_axi4.vhd has no signal initializers and awaits its async-reset refactor.
_HEXBUS_1TO1_REASON = "1:1 hexbus VHDL (V3 gold, not exported) keeps synchronous reset and initial values"
# Note: hdl/vhdl/interconnect/ref/axilxbar.vhd and hdl/vhdl/hexbus/hexbus_axil_top*.vhd have
# no signal initial values or async reset branches, so they already pass the static rules
# (listing them here would XPASS).
PENDING_CONVERSION = {
    **{f"ips/uart/vhdl/ref/{n}.vhd": _UART_REF_REASON
       for n in ("axiluart_phy", "axiluart_v2", "rxuart", "skidbuffer", "txuart_v2", "uart_phy_adapter", "ufifo")},
    "ips/axilgpio/vhdl/ref/axilgpio.vhd": _GPIO_REF_REASON,
    "hdl/vhdl/interconnect/ref/addrdecode.vhd": _INTERCONNECT_REF_REASON,
    "hdl/vhdl/cmd_seq/cmd_seq_core.vhd": _CMD_SEQ_REASON,
    "hdl/vhdl/cmd_seq/cmd_seq.vhd": _CMD_SEQ_REASON,
    **{f"hdl/vhdl/hexbus/{n}.vhd": _HEXBUS_1TO1_REASON
       for n in (
           "hbdechex", "hbpack", "hbdeword", "hbgenhex", "hbidle", "hbnewline",
           "hbints", "hbauto", "hbexecaxi", "rxuartlite", "txuartlite",
       )},
}


def discover_vhdl_files():
    """Return sorted repo-relative POSIX paths of all scoped ``.vhd`` files."""
    found = set()
    for base in SCAN_DIRS:
        if base.is_dir():
            for path in base.rglob("*.vhd"):
                found.add(path.relative_to(ROOT).as_posix())
    for extra in EXTRA_FILES:
        if extra.is_file():
            found.add(extra.relative_to(ROOT).as_posix())
    return sorted(found)


ALL_VHDL_FILES = discover_vhdl_files()


def _line_of(text, pos):
    return text.count("\n", 0, pos) + 1


def _blank_preserving_newlines(chunk):
    return "".join("\n" if ch == "\n" else " " for ch in chunk)


def _match_paren(text, open_idx):
    depth = 0
    for idx in range(open_idx, len(text)):
        ch = text[idx]
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0:
                return idx
    return -1


def _strip_comments_and_mask_strings(text):
    """Strip ``--`` comments and blank string-literal contents, preserving line numbers."""
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    out_lines = []
    for line in normalized.split("\n"):
        out = []
        i = 0
        n = len(line)
        in_str = False
        while i < n:
            ch = line[i]
            if in_str:
                if ch == '"':
                    if i + 1 < n and line[i + 1] == '"':
                        out.append("  ")
                        i += 2
                    else:
                        out.append('"')
                        in_str = False
                        i += 1
                else:
                    out.append(" ")
                    i += 1
                continue

            if ch == "-" and i + 1 < n and line[i + 1] == "-":
                break
            if (
                ch == "'"
                and i + 2 < n
                and line[i + 2] == "'"
                and (i == 0 or not (line[i - 1].isalnum() or line[i - 1] in "_)"))
            ):
                if line[i + 1] == '"':
                    out.append("' '")
                else:
                    out.append(line[i : i + 3])
                i += 3
                continue
            if ch == '"':
                out.append('"')
                in_str = True
                i += 1
                continue
            out.append(ch)
            i += 1
        out_lines.append("".join(out))
    return "\n".join(out_lines)


_DECL_TOK_RE = re.compile(r"\(|\)|:=|=>|:|;|\b[A-Za-z]\w*\b")
_IDENT_LIST_RE = re.compile(r"^[A-Za-z]\w*(?:\s*,\s*[A-Za-z]\w*)*$")
_END_IGNORES = frozenset({"if", "case", "loop", "for", "while", "record"})


def _find_block_begin(masked, start_pos):
    """Find the ``begin`` keyword opening a process or architecture body (skipping subprograms)."""
    depth = 0
    subprog_depth = 0
    tokens = list(_DECL_TOK_RE.finditer(masked, start_pos))
    idx = 0
    while idx < len(tokens):
        m = tokens[idx]
        tok = m.group(0)
        low = tok.lower()
        if tok == "(":
            depth += 1
        elif tok == ")":
            depth = max(0, depth - 1)
        elif depth == 0:
            prev_low = tokens[idx - 1].group(0).lower() if idx > 0 else ""
            if low in ("function", "procedure") and prev_low != "end":
                # A forward declaration ends at ';' before 'is'; a body has 'is' first.
                look = idx + 1
                pdepth = 0
                while look < len(tokens):
                    ltok = tokens[look].group(0)
                    llow = ltok.lower()
                    if ltok == "(":
                        pdepth += 1
                    elif ltok == ")":
                        pdepth = max(0, pdepth - 1)
                    elif pdepth == 0:
                        if llow == "is":
                            subprog_depth += 1
                            break
                        if ltok == ";":
                            break
                    look += 1
            elif low == "end" and subprog_depth > 0:
                nxt = tokens[idx + 1].group(0).lower() if idx + 1 < len(tokens) else ""
                if nxt not in _END_IGNORES:
                    subprog_depth -= 1
            elif low == "begin" and subprog_depth == 0:
                return m.end()
        idx += 1
    return -1


_PROCESS_KW_RE = re.compile(r"\bprocess\b", re.IGNORECASE)
_END_PROCESS_RE = re.compile(r"\bend\s+process\b", re.IGNORECASE)


def _iter_process_bodies(masked):
    """Yield ``(proc_start, sens_text, sens_offset, body_start, body_text)`` for each process."""
    pos = 0
    while True:
        m = _PROCESS_KW_RE.search(masked, pos)
        if not m:
            break
        prefix = masked[max(0, m.start() - 16) : m.start()]
        if re.search(r"\bend\s+$", prefix, re.IGNORECASE):
            pos = m.end()
            continue
        end_m = _END_PROCESS_RE.search(masked, m.end())
        if not end_m:
            break

        after = m.end()
        while after < end_m.start() and masked[after].isspace():
            after += 1
        sens_text = ""
        sens_offset = after
        if after < end_m.start() and masked[after] == "(":
            close_p = _match_paren(masked, after)
            if close_p != -1 and close_p < end_m.start():
                sens_text = masked[after + 1 : close_p]
                sens_offset = after + 1
                after = close_p + 1

        body_start = _find_block_begin(masked[: end_m.start()], after)
        if body_start != -1:
            yield (m.start(), sens_text, sens_offset, body_start, masked[body_start : end_m.start()])
        pos = end_m.end()


def check_ascii(rel, raw):
    """Rule (a): whole file (including comments) must be 7-bit ASCII only."""
    violations = []
    for lineno, line_bytes in enumerate(raw.splitlines(), start=1):
        for col, byte in enumerate(line_bytes, start=1):
            if byte >= 0x80:
                violations.append(
                    f"{rel}:{lineno}: non-ASCII byte 0x{byte:02X} at col {col} "
                    "(7-bit ASCII only, including comments)"
                )
                break
    return violations


def check_no_signal_init(rel, masked):
    """Rule (b): no ``:=`` initial value on any synthesised ``signal`` declaration (RST-07)."""
    violations = []
    tokens = list(_DECL_TOK_RE.finditer(masked))
    paren_depth = 0
    prev_tok = ""
    i = 0
    n = len(tokens)
    while i < n:
        tok = tokens[i].group(0)
        low = tok.lower()
        if tok == "(":
            paren_depth += 1
            prev_tok = "("
        elif tok == ")":
            paren_depth = max(0, paren_depth - 1)
            prev_tok = ")"
        elif paren_depth == 0 and low == "signal" and prev_tok in ("", ";", ")", "is", "generate", "block"):
            sig_start = tokens[i].start()
            after_sig = tokens[i].end()
            first_colon = None
            has_init = False
            j = i + 1
            while j < n:
                jtok = tokens[j].group(0)
                if jtok == "(":
                    paren_depth += 1
                elif jtok == ")":
                    paren_depth = max(0, paren_depth - 1)
                elif paren_depth == 0:
                    if jtok == ":" and first_colon is None:
                        first_colon = tokens[j].start()
                    elif jtok == ":=" and first_colon is not None:
                        has_init = True
                    elif jtok == ";":
                        break
                j += 1
            if first_colon is not None and has_init:
                header = masked[after_sig:first_colon].strip()
                if _IDENT_LIST_RE.match(header):
                    names = " ".join(header.split())
                    lineno = _line_of(masked, sig_start)
                    violations.append(
                        f"{rel}:{lineno}: signal '{names}' has ':=' initial value "
                        "(forbidden on synthesised signals, RST-07)"
                    )
            prev_tok = ";"
            i = j + 1
            continue
        elif paren_depth == 0:
            prev_tok = low
        i += 1
    return violations


_PROC_IF_RE = re.compile(
    r"\bend\s+if\b|\belsif\b(.*?)\bthen\b|\bif\b(.*?)\bthen\b",
    re.IGNORECASE | re.DOTALL,
)
_CLOCK_EDGE_RE = re.compile(r"\brising_edge\s*\(|\bfalling_edge\s*\(|'event\b", re.IGNORECASE)
_COMPOUND_OP_RE = re.compile(r"\b(and|or|xor|nand|nor|xnor)\b", re.IGNORECASE)


def check_async_reset_condition(rel, masked):
    """Rule (c): async reset branch before ``rising_edge`` must test only the reset signal (RST-13)."""
    violations = []
    for _, _, _, body_start, body_text in _iter_process_bodies(masked):
        if_stack = []
        for m in _PROC_IF_RE.finditer(body_text):
            full = m.group(0)
            low = full.lstrip().lower()
            if low.startswith("end"):
                if if_stack:
                    if_stack.pop()
                continue
            lineno = _line_of(masked, body_start + m.start())
            if low.startswith("if"):
                if_stack.append([(lineno, m.group(1 if m.group(1) is not None else 2))])
                continue
            # elsif <cond> then
            cond = m.group(1) or ""
            if not if_stack:
                continue
            if _CLOCK_EDGE_RE.search(cond):
                branches = if_stack[-1]
                if len(branches) > 1:
                    violations.append(
                        f"{rel}:{branches[1][0]}: multiple async branches before clock edge "
                        "(only a single reset branch is allowed, RST-13)"
                    )
                for br_line, br_cond in branches:
                    if _COMPOUND_OP_RE.search(br_cond):
                        summary = " ".join(br_cond.split())
                        violations.append(
                            f"{rel}:{br_line}: async reset condition must test only the reset "
                            f"signal (found compound condition in 'if {summary} then', RST-13)"
                        )
            else:
                if_stack[-1].append((lineno, cond))
    return violations


_PROC_ALL_RE = re.compile(r"\bprocess\s*\(\s*all\s*\)", re.IGNORECASE)
_V2008_OP_RE = re.compile(r"\?(?:/=|<=|>=|=|<|>|\?|:)")
_WITH_KW_RE = re.compile(r"\bwith\b", re.IGNORECASE)
_SEG_SPLIT_RE = re.compile(r";|\bthen\b|\bloop\b|=>|\bbegin\b|\bis\b|\bgenerate\b", re.IGNORECASE)
_NON_ASSIGN_START_RE = re.compile(
    r"^(?:if|elsif|while|for|case|when|exit|next|wait|assert|report|return|null|end)\b",
    re.IGNORECASE,
)
_LEADING_ELSE_RE = re.compile(r"^else\b\s*", re.IGNORECASE)
_ASSIGN_OP_RE = re.compile(r"<=|:=")
_WHEN_KW_RE = re.compile(r"\bwhen\b", re.IGNORECASE)

_ENTITY_RE = re.compile(r"\bentity\s+([A-Za-z]\w*)\s+is\b(.*?)\bend\b", re.IGNORECASE | re.DOTALL)
_PORT_KW_RE = re.compile(r"\bport\s*\(", re.IGNORECASE)
_PORT_ITEM_RE = re.compile(
    r"^\s*(?:signal\s+)?([A-Za-z]\w*(?:\s*,\s*[A-Za-z]\w*)*)\s*:\s*out\b",
    re.IGNORECASE,
)
_ARCH_RE = re.compile(
    r"\barchitecture\s+[A-Za-z]\w*\s+of\s+([A-Za-z]\w*)\s+is\b",
    re.IGNORECASE,
)
_MAP_KW_RE = re.compile(r"\b(?:port|generic)\s+map\s*\(", re.IGNORECASE)
_COND_EXPR_RE = re.compile(
    r"\bend\s+(?:if|case)\b"
    r"|\b(?:if|elsif)\b((?:(?!;|\bgenerate\b).)*?)\bthen\b"
    r"|\bcase\b([^;]*?)\bis\b"
    r"|\bwith\b([^;]*?)\bselect\b",
    re.IGNORECASE | re.DOTALL,
)
_IDENT_RE = re.compile(r"\b([A-Za-z]\w*)\b")


def _split_segments(text, base_offset):
    """Split ``text`` into statement/branch segments with absolute start offsets."""
    last = 0
    for m in _SEG_SPLIT_RE.finditer(text):
        yield (base_offset + last, text[last : m.start()])
        last = m.end()
    if last < len(text):
        yield (base_offset + last, text[last:])


def _assignment_rhs(seg_text):
    """Return ``(rhs_offset, rhs_text)`` if ``seg_text`` is an assignment, else ``None``."""
    stripped = seg_text.lstrip()
    lead = len(seg_text) - len(stripped)
    else_m = _LEADING_ELSE_RE.match(stripped)
    if else_m:
        lead += else_m.end()
        stripped = stripped[else_m.end() :]
    if not stripped or _NON_ASSIGN_START_RE.match(stripped):
        return None
    op_m = _ASSIGN_OP_RE.search(stripped)
    if not op_m:
        return None
    return (lead + op_m.end(), stripped[op_m.end() :])


def _blank_port_generic_maps(arch_body):
    """Replace ``port map (...)`` and ``generic map (...)`` regions with spaces."""
    chars = list(arch_body)
    pos = 0
    while True:
        m = _MAP_KW_RE.search(arch_body, pos)
        if not m:
            break
        open_p = m.end() - 1
        close_p = _match_paren(arch_body, open_p)
        if close_p == -1:
            break
        for idx in range(m.start(), close_p + 1):
            if chars[idx] != "\n":
                chars[idx] = " "
        pos = close_p + 1
    return "".join(chars)


def _extract_entity_out_ports(masked):
    """Return ``{entity_name_lower: {out_port_lower: original_name}}``."""
    entities = {}
    for m in _ENTITY_RE.finditer(masked):
        ename = m.group(1).lower()
        body = m.group(2)
        pm = _PORT_KW_RE.search(body)
        if not pm:
            continue
        close_p = _match_paren(body, pm.end() - 1)
        if close_p == -1:
            continue
        port_list = body[pm.end() : close_p]
        outs = {}
        for item in port_list.split(";"):
            im = _PORT_ITEM_RE.match(item)
            if im:
                for raw_name in im.group(1).split(","):
                    clean = raw_name.strip()
                    outs[clean.lower()] = clean
        if outs:
            entities[ename] = outs
    return entities


def _find_out_port_reads(rel, masked, arch_body, body_offset, out_ports):
    """Check read contexts in ``arch_body`` for references to any ``out`` port."""
    violations = []
    seen = set()

    def scan_expr(expr_text, expr_offset):
        for im in _IDENT_RE.finditer(expr_text):
            ident = im.group(1)
            if ident.lower() not in out_ports:
                continue
            # Ignore record field selection (.field) and VHDL-93 attributes (port'length).
            if im.start() > 0 and expr_text[im.start() - 1] == ".":
                continue
            if im.end() < len(expr_text) and expr_text[im.end()] == "'":
                continue
            abs_pos = expr_offset + im.start()
            lineno = _line_of(masked, abs_pos)
            key = (lineno, ident.lower())
            if key in seen:
                continue
            seen.add(key)
            violations.append(
                f"{rel}:{lineno}: VHDL-2008 read of 'out' port '{ident}' inside "
                "architecture is forbidden; use an internal signal"
            )

    # 1) Process sensitivity lists inside the architecture body.
    for _, sens_text, sens_offset, _, _ in _iter_process_bodies(arch_body):
        if sens_text:
            scan_expr(sens_text, body_offset + sens_offset)

    # 2) Conditions and selectors (if / elsif / case / with ... select).
    for cm in _COND_EXPR_RE.finditer(arch_body):
        grp = next((g for g in (1, 2, 3) if cm.group(g) is not None), None)
        if grp is not None:
            scan_expr(cm.group(grp), body_offset + cm.start(grp))

    # 3) Right-hand sides of signal/variable assignments.
    for seg_offset, seg_text in _split_segments(arch_body, body_offset):
        rhs = _assignment_rhs(seg_text)
        if rhs is not None:
            rhs_rel, rhs_text = rhs
            scan_expr(rhs_text, seg_offset + rhs_rel)

    return violations


def check_no_vhdl2008(rel, masked):
    """Rule (d): forbid VHDL-2008 constructs listed in ``docs/VHDL_CODING_RULES.md`` §2.1."""
    violations = []

    for m in _PROC_ALL_RE.finditer(masked):
        lineno = _line_of(masked, m.start())
        violations.append(
            f"{rel}:{lineno}: VHDL-2008 'process (all)' is forbidden; "
            "list sensitivity signals explicitly"
        )

    for m in _V2008_OP_RE.finditer(masked):
        lineno = _line_of(masked, m.start())
        violations.append(f"{rel}:{lineno}: VHDL-2008 operator '{m.group(0)}' is forbidden")

    for _, _, _, body_start, body_text in _iter_process_bodies(masked):
        for wm in _WITH_KW_RE.finditer(body_text):
            lineno = _line_of(masked, body_start + wm.start())
            violations.append(
                f"{rel}:{lineno}: VHDL-2008 selected assignment ('with ... select') "
                "inside a process is forbidden"
            )
        for seg_offset, seg_text in _split_segments(body_text, body_start):
            rhs = _assignment_rhs(seg_text)
            if rhs is not None and _WHEN_KW_RE.search(rhs[1]):
                lineno = _line_of(masked, seg_offset + rhs[0])
                violations.append(
                    f"{rel}:{lineno}: VHDL-2008 conditional assignment ('when ... else') "
                    "inside a process is forbidden"
                )

    entities = _extract_entity_out_ports(masked)
    if entities:
        arch_matches = list(_ARCH_RE.finditer(masked))
        for idx, am in enumerate(arch_matches):
            out_ports = entities.get(am.group(1).lower())
            if not out_ports:
                continue
            arch_end = arch_matches[idx + 1].start() if idx + 1 < len(arch_matches) else len(masked)
            arch_begin = _find_block_begin(masked[:arch_end], am.end())
            if arch_begin == -1:
                continue
            arch_body = _blank_port_generic_maps(masked[arch_begin:arch_end])
            violations.extend(_find_out_port_reads(rel, masked, arch_body, arch_begin, out_ports))

    return violations


def check_vhdl_file(rel):
    """Run all pure-Python static rules (a)-(d) on ``ROOT / rel``."""
    raw = (ROOT / rel).read_bytes()
    violations = check_ascii(rel, raw)
    text = raw.decode("latin-1")
    masked = _strip_comments_and_mask_strings(text)
    violations.extend(check_no_signal_init(rel, masked))
    violations.extend(check_async_reset_condition(rel, masked))
    violations.extend(check_no_vhdl2008(rel, masked))
    return violations


def _param_for_file(rel):
    if rel in PENDING_CONVERSION:
        return pytest.param(
            rel,
            marks=pytest.mark.xfail(strict=False, reason=PENDING_CONVERSION[rel]),
        )
    return rel


def test_vhdl_files_discovered():
    assert ALL_VHDL_FILES, "No .vhd files discovered"
    assert "docs/reset_templates/reset_bridge.vhd" in ALL_VHDL_FILES
    assert "ips/axilgpio/vhdl/axilgpio_pk.vhd" in ALL_VHDL_FILES
    missing_pending = sorted(set(PENDING_CONVERSION) - set(ALL_VHDL_FILES))
    assert not missing_pending, f"PENDING_CONVERSION lists non-existent files: {missing_pending}"


@pytest.mark.parametrize("rel_path", [_param_for_file(r) for r in ALL_VHDL_FILES])
def test_vhdl_static_rules(rel_path):
    violations = check_vhdl_file(rel_path)
    assert not violations, "\n".join(violations)


_ENTITY_DECL_RE = re.compile(r"\bentity\s+([A-Za-z]\w*)\s+is\b", re.IGNORECASE)
_WORK_INST_RE = re.compile(r"\bentity\s+work\.([A-Za-z]\w*)\b", re.IGNORECASE)


# An entity declared in more than one file (the UART's 1:1 ref/ copies and the reset-refactored
# files) resolves to the file in the user's own folder, else to the one named here, else to the
# copy outside a ref/ folder.
DEP_OVERRIDE = {
    # the 1:1 ref/axilgpio uses the 1:1 skid buffer
    ("ips/axilgpio/vhdl/ref/axilgpio.vhd", "skidbuffer"): "ips/uart/vhdl/ref/skidbuffer.vhd",
    # the 1:1 ref/axilxbar uses the 1:1 skid buffer
    ("hdl/vhdl/interconnect/ref/axilxbar.vhd", "skidbuffer"): "ips/uart/vhdl/ref/skidbuffer.vhd",
}


def _pick(user_rel, entity, candidates):
    if (user_rel, entity) in DEP_OVERRIDE:
        return DEP_OVERRIDE[(user_rel, entity)]
    same = [c for c in candidates if c.rsplit("/", 1)[0] == user_rel.rsplit("/", 1)[0]]
    if same:
        return same[0]
    plain = [c for c in candidates if "/ref/" not in c]
    return (plain or candidates)[0]


def _dep_order(target_rel):
    """Return dependency-ordered list of repo-relative files ending with ``target_rel``."""
    entity_to_files = {}
    deps_by_file = {}
    for rel in ALL_VHDL_FILES:
        masked = _strip_comments_and_mask_strings((ROOT / rel).read_text(encoding="latin-1"))
        for em in _ENTITY_DECL_RE.finditer(masked):
            entity_to_files.setdefault(em.group(1).lower(), []).append(rel)
        deps_by_file[rel] = [wm.group(1).lower() for wm in _WORK_INST_RE.finditer(masked)]

    ordered = []
    visiting = set()
    visited = set()

    def visit(rel):
        if rel in visited or rel in visiting:
            return
        visiting.add(rel)
        for dep_ent in deps_by_file.get(rel, ()):
            cands = entity_to_files.get(dep_ent)
            dep_rel = _pick(rel, dep_ent, cands) if cands else None
            if dep_rel and dep_rel != rel:
                visit(dep_rel)
        visiting.remove(rel)
        visited.add(rel)
        ordered.append(rel)

    visit(target_rel)
    return ordered


@pytest.mark.skipif(not shutil.which("ghdl"), reason="ghdl not installed")
@pytest.mark.parametrize("rel_path", ALL_VHDL_FILES)
def test_vhdl_strict_93_ghdl(rel_path, tmp_path):
    """Rule (e): optional strict VHDL-93 analysis when ``ghdl`` is on PATH."""
    order = _dep_order(rel_path)
    for dep_rel in order[:-1]:
        res = subprocess.run(
            ["ghdl", "-a", "--std=93", f"--workdir={tmp_path}", str(ROOT / dep_rel)],
            capture_output=True,
            text=True,
        )
        assert res.returncode == 0, f"prerequisite {dep_rel} failed:\n{res.stderr}"

    res = subprocess.run(
        ["ghdl", "-a", "--std=93", "-Wall", f"--workdir={tmp_path}", str(ROOT / rel_path)],
        capture_output=True,
        text=True,
    )
    assert res.returncode == 0 and not res.stderr.strip(), res.stderr


# ---------------------------------------------------------------------------
# Focused unit tests for each pure-Python rule
# ---------------------------------------------------------------------------


def test_rule_ascii_catches_non_ascii_in_comment_and_code():
    raw = b"-- Turkish comment: \xc3\xa7\nsignal ok : std_logic;\nsignal bad_\xc3\xbc : std_logic;\n"
    v = check_ascii("sample.vhd", raw)
    assert len(v) == 2
    assert "sample.vhd:1:" in v[0]
    assert "sample.vhd:3:" in v[1]
    assert check_ascii("clean.vhd", b"-- plain ASCII\nsignal ok : std_logic;\n") == []


def test_rule_no_signal_init_precision():
    vhdl = """\
entity demo is
    generic (
        WIDTH : positive := 8
    );
    port (
        clk : in std_logic
    );
end entity demo;

architecture rtl of demo is
    constant C_INIT : std_logic_vector(7 downto 0) := x"00";
    signal bad_one : std_logic := '0';
    signal good_one : std_logic;
    signal a, b : std_logic_vector(3 downto 0)
        := (others => '0');
    -- signal commented_out : std_logic := '1';
    attribute altera_attribute : string;
    attribute altera_attribute of good_one : signal is "PRESERVE := 1";
    function helper(n : positive) return natural is
        variable acc : natural := 0;
    begin
        acc := n + 1;
        return acc;
    end function;
    procedure helper_proc(signal p : inout std_logic := '0') is
    begin
        p <= '1';
    end procedure;
begin
    gen : if true generate
        signal bad_in_gen : std_logic := '1';
    begin
    end generate;
end architecture rtl;
"""
    masked = _strip_comments_and_mask_strings(vhdl)
    v = check_no_signal_init("demo.vhd", masked)
    assert len(v) == 3, v
    assert "demo.vhd:12:" in v[0] and "bad_one" in v[0]
    assert "demo.vhd:14:" in v[1] and "a, b" in v[1]
    assert "demo.vhd:31:" in v[2] and "bad_in_gen" in v[2]


def test_rule_async_reset_condition():
    vhdl = """\
architecture rtl of demo is
begin
    good_proc : process (clk, rst_n)
    begin
        if rst_n = '0' then
            if OPT then
                q <= '1';
            end if;
        elsif rising_edge(clk) then
            q <= d;
        end if;
    end process;

    bad_and_proc : process (clk, rst_n)
    begin
        if rst_n = '0' and en = '1' then
            q <= '0';
        elsif rising_edge(clk) then
            q <= d;
        end if;
    end process;

    bad_or_proc : process (clk, rst_n)
    begin
        if rst_n = '0' or clr = '1' then
            q <= '0';
        elsif rising_edge(clk) then
            q <= d;
        end if;
    end process;

    sync_proc : process (clk)
    begin
        if rising_edge(clk) then
            if rst = '1' or clr = '1' then
                q <= '0';
            end if;
        end if;
    end process;
end architecture rtl;
"""
    masked = _strip_comments_and_mask_strings(vhdl)
    v = check_async_reset_condition("demo.vhd", masked)
    assert len(v) == 2, v
    assert "demo.vhd:16:" in v[0]
    assert "demo.vhd:25:" in v[1]


def test_rule_no_vhdl2008():
    vhdl = """\
entity demo is
    port (
        clk     : in  std_logic;
        d       : in  std_logic;
        q_out   : out std_logic;
        ok_out  : out std_logic;
        vec_out : out std_logic_vector(3 downto 0)
    );
end entity demo;

architecture rtl of demo is
    signal sel   : std_logic;
    signal ok_i  : std_logic;
    signal seen  : std_logic;
    signal a, b  : std_logic;
    -- process (all) ?= ?? should be ignored in comments
begin
    -- Allowed concurrent conditional & selected assignments outside process
    a <= '1' when sel = '1' else '0';
    with sel select b <= '1' when '1', '0' when others;
    ok_out <= ok_i;

    -- Allowed attribute read on out port
    sel <= '1' when vec_out'length = 4 else '0';

    -- Allowed port map connection on out port
    u_sub : entity work.sub
        port map (o => ok_out);

    p_bad_all : process(all)
    begin
        if sel ?= '1' then
            a <= '1' when d = '1' else '0';
        end if;
        with sel select b <= '1' when '1', '0' when others;
        if ?? d then
            seen <= q_out;
        end if;
    end process;

    p_bad_sens : process (q_out)
    begin
        if q_out = '1' then
            seen <= '1';
        end if;
    end process;

    p_ok : process (clk)
    begin
        if rising_edge(clk) then
            if sel <= '1' then
                case sel is
                    when '1'    => ok_i <= d;
                    when others => ok_i <= '0';
                end case;
            end if;
        end if;
    end process;
end architecture rtl;
"""
    masked = _strip_comments_and_mask_strings(vhdl)
    v = check_no_vhdl2008("demo.vhd", masked)
    joined = "\n".join(v)
    assert "process (all)" in joined
    assert "'?='" in joined
    assert "'??'" in joined
    assert "conditional assignment" in joined
    assert "selected assignment" in joined
    assert "'q_out'" in joined
    assert "'ok_out'" not in joined
    assert "'vec_out'" not in joined
