"""VHDL-93 entity, generic-clause, and literal utilities.

Parses VHDL-93 entity headers (generics and ports), converts Verilog-style parameter values into
typed VHDL-93 literals with strict width and range checking, and emits VHDL-93 generic maps,
direct entity instantiations, and thin per-instance wrapper entities.

No Qt dependencies.
"""

from dataclasses import dataclass, field
import re
from typing import Any, Dict, List, Mapping, Optional, Tuple


class VhdlParseError(ValueError):
    """Raised when VHDL entity text or expressions cannot be parsed."""


class VhdlValueError(ValueError):
    """Raised when a parameter value does not match a VHDL generic's type, width, or range."""


INT32_MIN = -(1 << 31)
INT32_MAX = (1 << 31) - 1

_BASE_INT_BOUNDS = {
    "integer": (INT32_MIN, INT32_MAX),
    "natural": (0, INT32_MAX),
    "positive": (1, INT32_MAX),
}

_ATTR_INTS = {
    "integer'low": INT32_MIN,
    "integer'high": INT32_MAX,
    "natural'low": 0,
    "natural'high": INT32_MAX,
    "positive'low": 1,
    "positive'high": INT32_MAX,
}

_IDENT_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")
_ENTITY_START_RE = re.compile(r"\bentity\s+([A-Za-z][A-Za-z0-9_]*)\s+is\b", re.IGNORECASE)
_ARCH_START_RE = re.compile(r"\barchitecture\s+[A-Za-z][A-Za-z0-9_]*\s+of\b", re.IGNORECASE)
_GENERIC_KW_RE = re.compile(r"\bgeneric\s*\(", re.IGNORECASE)
_PORT_KW_RE = re.compile(r"\bport\s*\(", re.IGNORECASE)
_CONST_DECL_RE = re.compile(
    r"\bconstant\s+([A-Za-z][A-Za-z0-9_]*)\s*:\s*[^:;]+?:=\s*([^;]+?)\s*;",
    re.IGNORECASE | re.DOTALL,
)
_PORT_ITEM_RE = re.compile(
    r"^\s*(?:signal\s+)?(.+?)\s*:\s*(in|out|inout|buffer)\s+(.+?)\s*$",
    re.IGNORECASE | re.DOTALL,
)
_SLV_RANGE_RE = re.compile(
    r"^(?:ieee\.std_logic_1164\.)?std_logic_vector\s*\(\s*(.+?)\s+(downto|to)\s+(.+?)\s*\)$",
    re.IGNORECASE | re.DOTALL,
)
_INT_RANGE_RE = re.compile(
    r"^(?:std\.standard\.)?(integer|natural|positive)(?:\s+range\s+(.+?)\s+(to|downto)\s+(.+))?$",
    re.IGNORECASE | re.DOTALL,
)

# Verilog / VHDL literal patterns
_V_SIZED_RE = re.compile(r"^([+-])?\s*(\d[\d_]*)\s*'\s*([sS])?([bBoOdDhH])\s*([0-9a-fA-F_]+)$")
_V_UNSIZED_RE = re.compile(r"^([+-])?\s*'\s*([sS])?([bBoOdDhH])\s*([0-9a-fA-F_]+)$")
_HEX_0X_RE = re.compile(r"^([+-])?\s*0[xX]([0-9a-fA-F_]+)$")
_DEC_INT_RE = re.compile(r"^([+-])?\s*(\d[\d_]*)$")
_VHDL_HEX_RE = re.compile(r'^[xX]"([0-9a-fA-F_]+)"$')
_VHDL_BIN_RE = re.compile(r'^[bB]"([01_]+)"$')
_VHDL_OCT_RE = re.compile(r'^[oO]"([0-7_]+)"$')
_VHDL_STR_BITS_RE = re.compile(r'^"([01]+)"$')
_VHDL_CHAR_BIT_RE = re.compile(r"^'([01])'$")


@dataclass(frozen=True)
class Generic:
    """Parsed VHDL entity generic declaration."""

    name: str
    kind: str               # "std_logic_vector" | "boolean" | "integer" | "natural" | "positive" | "std_logic" | "other"
    type_text: str
    width: Optional[int] = None
    direction: str = ""
    range_low: Optional[int] = None
    range_high: Optional[int] = None
    default: Optional[str] = None


@dataclass(frozen=True)
class Port:
    """Parsed VHDL entity port declaration."""

    name: str
    direction: str          # "in" | "out" | "inout" | "buffer"
    type_text: str


@dataclass(frozen=True)
class Entity:
    """Parsed VHDL entity header."""

    name: str
    generics: List[Generic] = field(default_factory=list)
    ports: List[Port] = field(default_factory=list)

    def generic(self, name: str) -> Optional[Generic]:
        low = name.lower()
        return next((g for g in self.generics if g.name.lower() == low), None)

    def port(self, name: str) -> Optional[Port]:
        low = name.lower()
        return next((p for p in self.ports if p.name.lower() == low), None)


# =============================================================================
# Comment stripping & lexical helpers
# =============================================================================
def strip_comments(text: str) -> str:
    """Remove VHDL ``--`` comments while preserving string and character literals."""
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    out_lines: List[str] = []
    for line in normalized.split("\n"):
        out: List[str] = []
        i = 0
        n = len(line)
        in_str = False
        while i < n:
            ch = line[i]
            if in_str:
                out.append(ch)
                if ch == '"':
                    if i + 1 < n and line[i + 1] == '"':
                        out.append('"')
                        i += 2
                        continue
                    in_str = False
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
                out.append(line[i : i + 3])
                i += 3
                continue
            if ch == '"':
                in_str = True
                out.append(ch)
                i += 1
                continue
            out.append(ch)
            i += 1
        out_lines.append("".join(out))
    return "\n".join(out_lines)


def _matching_paren(text: str, open_idx: int) -> int:
    """Return index of matching ')' for '(' at ``open_idx``, ignoring string literals."""
    depth = 0
    i = open_idx
    n = len(text)
    in_str = False
    while i < n:
        ch = text[i]
        if in_str:
            if ch == '"':
                if i + 1 < n and text[i + 1] == '"':
                    i += 2
                    continue
                in_str = False
            i += 1
            continue
        if ch == '"':
            in_str = True
        elif (
            ch == "'"
            and i + 2 < n
            and text[i + 2] == "'"
            and (i == 0 or not (text[i - 1].isalnum() or text[i - 1] in "_)"))
        ):
            i += 3
            continue
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    raise VhdlParseError("Unbalanced parentheses in VHDL entity")


def _split_top(text: str, sep: str) -> List[str]:
    """Split ``text`` at ``sep`` outside parentheses and string literals."""
    out: List[str] = []
    cur: List[str] = []
    depth = 0
    i = 0
    n = len(text)
    in_str = False
    while i < n:
        ch = text[i]
        if in_str:
            cur.append(ch)
            if ch == '"':
                if i + 1 < n and text[i + 1] == '"':
                    cur.append('"')
                    i += 2
                    continue
                in_str = False
            i += 1
            continue
        if ch == '"':
            in_str = True
            cur.append(ch)
        elif (
            ch == "'"
            and i + 2 < n
            and text[i + 2] == "'"
            and (i == 0 or not (text[i - 1].isalnum() or text[i - 1] in "_)"))
        ):
            cur.append(text[i : i + 3])
            i += 3
            continue
        elif ch == "(":
            depth += 1
            cur.append(ch)
        elif ch == ")":
            depth -= 1
            cur.append(ch)
        elif ch == sep and depth == 0:
            out.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
        i += 1
    out.append("".join(cur))
    return out


def _split_first_assign(text: str) -> Tuple[str, Optional[str]]:
    """Split at the first top-level ':=' outside strings."""
    depth = 0
    i = 0
    n = len(text)
    in_str = False
    while i < n:
        ch = text[i]
        if in_str:
            if ch == '"':
                if i + 1 < n and text[i + 1] == '"':
                    i += 2
                    continue
                in_str = False
            i += 1
            continue
        if ch == '"':
            in_str = True
        elif (
            ch == "'"
            and i + 2 < n
            and text[i + 2] == "'"
            and (i == 0 or not (text[i - 1].isalnum() or text[i - 1] in "_)"))
        ):
            i += 3
            continue
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        elif depth == 0 and ch == ":" and i + 1 < n and text[i + 1] == "=":
            return text[:i], text[i + 2 :]
        i += 1
    return text, None


def _split_first_colon(text: str) -> Tuple[str, str]:
    """Split at the first top-level ':' (not ':=') outside strings."""
    depth = 0
    i = 0
    n = len(text)
    in_str = False
    while i < n:
        ch = text[i]
        if in_str:
            if ch == '"':
                if i + 1 < n and text[i + 1] == '"':
                    i += 2
                    continue
                in_str = False
            i += 1
            continue
        if ch == '"':
            in_str = True
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        elif depth == 0 and ch == ":":
            if i + 1 < n and text[i + 1] == "=":
                raise VhdlParseError(f"Expected ':' before ':=' in declaration: {text.strip()[:60]}")
            return text[:i], text[i + 1 :]
        i += 1
    raise VhdlParseError(f"Missing ':' in declaration: {text.strip()[:60]}")


def _norm_ws(text: str) -> str:
    return " ".join(text.split())


# =============================================================================
# Safe VHDL integer expression evaluator
# =============================================================================
_EXPR_LIMIT = 1 << 64
_EXPR_TOK_RE = re.compile(
    r"\s*(?:"
    r"(?P<based>\d[\d_]*#[0-9a-fA-F_]+#)"
    r"|(?P<attr>[A-Za-z][A-Za-z0-9_]*'(?:low|high))"
    r"|(?P<num>\d[\d_]*)"
    r"|(?P<id>[A-Za-z][A-Za-z0-9_]*)"
    r"|(?P<op>\*\*|[+\-*/()])"
    r")",
    re.IGNORECASE,
)


def _trunc_div(a: int, b: int) -> int:
    if b == 0:
        raise VhdlParseError("Division by zero in VHDL expression")
    q = abs(a) // abs(b)
    return -q if (a < 0) ^ (b < 0) else q


def _vhdl_rem(a: int, b: int) -> int:
    if b == 0:
        raise VhdlParseError("Remainder by zero in VHDL expression")
    return a - _trunc_div(a, b) * b


def _vhdl_mod(a: int, b: int) -> int:
    if b == 0:
        raise VhdlParseError("Modulo by zero in VHDL expression")
    return a % b


def _eval_int(expr: str, env: Mapping[str, Any], depth: int, seen: frozenset) -> int:
    if depth > 20:
        raise VhdlParseError(f"VHDL expression nesting too deep: {expr}")
    text = str(expr).strip()
    if not text:
        raise VhdlParseError("Empty VHDL integer expression")

    toks: List[Tuple[str, Any]] = []
    pos = 0
    while pos < len(text):
        m = _EXPR_TOK_RE.match(text, pos)
        if not m or m.end() == pos:
            raise VhdlParseError(f"Cannot evaluate VHDL expression: {expr}")
        kind = m.lastgroup
        raw = m.group(kind)
        if kind == "based":
            base_s, digits_s = raw.split("#", 1)
            base = int(base_s.replace("_", ""))
            digits = digits_s[:-1].replace("_", "")
            if not (2 <= base <= 16) or not digits:
                raise VhdlParseError(f"Invalid VHDL based literal: {raw}")
            try:
                toks.append(("num", int(digits, base)))
            except ValueError as exc:
                raise VhdlParseError(f"Invalid VHDL based literal: {raw}") from exc
        elif kind == "attr":
            toks.append(("num", _ATTR_INTS[raw.lower()]))
        elif kind == "num":
            toks.append(("num", int(raw.replace("_", ""))))
        elif kind == "id":
            low = raw.lower()
            if low in ("mod", "rem"):
                toks.append(("op", low))
            elif low == "abs":
                toks.append(("abs", low))
            else:
                toks.append(("id", raw))
        else:
            toks.append(("op", raw))
        pos = m.end()
    toks.append(("end", ""))
    idx = [0]

    def peek() -> Tuple[str, Any]:
        return toks[idx[0]]

    def take(want: Optional[str] = None) -> Tuple[str, Any]:
        t = toks[idx[0]]
        if want is not None and t[1] != want:
            raise VhdlParseError(f"Cannot evaluate VHDL expression: {expr}")
        idx[0] += 1
        return t

    def check_mag(v: int) -> int:
        if not -_EXPR_LIMIT <= v <= _EXPR_LIMIT:
            raise VhdlParseError(f"VHDL expression out of range: {expr}")
        return v

    def primary() -> int:
        kind, val = take()
        if kind == "num":
            return check_mag(val)
        if kind == "id":
            low = val.lower()
            if low in seen:
                raise VhdlParseError(f"Cyclic constant reference '{val}' in: {expr}")
            if low not in env:
                raise VhdlParseError(f"Unresolved identifier '{val}' in VHDL expression: {expr}")
            cval = env[low]
            if isinstance(cval, bool):
                raise VhdlParseError(f"Identifier '{val}' is boolean, expected integer")
            if isinstance(cval, int):
                return check_mag(cval)
            return _eval_int(str(cval), env, depth + 1, seen | {low})
        if val == "(":
            x = add_expr()
            take(")")
            return x
        raise VhdlParseError(f"Cannot evaluate VHDL expression: {expr}")

    def factor() -> int:
        if peek()[0] == "abs":
            take()
            return check_mag(abs(primary()))
        x = primary()
        if peek() == ("op", "**"):
            take()
            exp = primary()
            if not 0 <= exp <= 64:
                raise VhdlParseError(f"Exponent out of range in VHDL expression: {expr}")
            return check_mag(x ** exp)
        return x

    def unary() -> int:
        if peek()[0] == "op" and peek()[1] in ("+", "-"):
            op = take()[1]
            v = unary()
            return check_mag(-v if op == "-" else v)
        return factor()

    def term() -> int:
        x = unary()
        while peek()[0] == "op" and peek()[1] in ("*", "/", "mod", "rem"):
            op = take()[1]
            y = unary()
            if op == "*":
                x = check_mag(x * y)
            elif op == "/":
                x = check_mag(_trunc_div(x, y))
            elif op == "mod":
                x = check_mag(_vhdl_mod(x, y))
            else:
                x = check_mag(_vhdl_rem(x, y))
        return x

    def add_expr() -> int:
        x = term()
        while peek()[0] == "op" and peek()[1] in ("+", "-"):
            op = take()[1]
            y = term()
            x = check_mag(x + y if op == "+" else x - y)
        return x

    res = add_expr()
    if peek()[0] != "end":
        raise VhdlParseError(f"Cannot evaluate VHDL expression: {expr}")
    return res


def eval_vhdl_int(expr: str, constants: Optional[Mapping[str, Any]] = None) -> int:
    """Evaluate a constant VHDL integer expression using ``constants`` (case-insensitive)."""
    env = {str(k).lower(): v for k, v in (constants or {}).items()}
    return _eval_int(expr, env, 0, frozenset())


# =============================================================================
# Entity & generic parser
# =============================================================================
def _find_entity_end(text: str, start_idx: int) -> int:
    """Find the end offset of an entity declaration starting after 'entity <name> is'."""
    depth = 0
    i = start_idx
    n = len(text)
    in_str = False
    end_kw = re.compile(r"\bend\b(?:\s+entity\b)?(?:\s+[A-Za-z][A-Za-z0-9_]*)?\s*;", re.IGNORECASE)
    while i < n:
        ch = text[i]
        if in_str:
            if ch == '"':
                if i + 1 < n and text[i + 1] == '"':
                    i += 2
                    continue
                in_str = False
            i += 1
            continue
        if ch == '"':
            in_str = True
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth = max(0, depth - 1)
        elif depth == 0 and (ch == "e" or ch == "E"):
            if i == 0 or not (text[i - 1].isalnum() or text[i - 1] == "_"):
                m = end_kw.match(text, i)
                if m:
                    return m.end()
        i += 1
    raise VhdlParseError("Unterminated VHDL entity declaration")


def _extract_clause(header: str, kw_re: re.Pattern) -> Optional[str]:
    m = kw_re.search(header)
    if not m:
        return None
    open_p = m.end() - 1
    close_p = _matching_paren(header, open_p)
    return header[m.end() : close_p]


def _parse_generic_type(type_raw: str, env: Mapping[str, Any]) -> Tuple[str, Optional[int], str, Optional[int], Optional[int], str]:
    t = _norm_ws(type_raw)
    t = re.sub(r"^in\s+", "", t, flags=re.IGNORECASE)
    tl = t.lower()

    if tl in ("boolean", "std.standard.boolean"):
        return "boolean", None, "", None, None, t
    if tl in ("std_logic", "std_ulogic", "ieee.std_logic_1164.std_logic", "ieee.std_logic_1164.std_ulogic"):
        return "std_logic", 1, "", None, None, t

    m_slv = _SLV_RANGE_RE.match(t)
    if m_slv:
        left_s, direction, right_s = m_slv.group(1), m_slv.group(2).lower(), m_slv.group(3)
        try:
            left = eval_vhdl_int(left_s, env)
            right = eval_vhdl_int(right_s, env)
        except VhdlParseError:
            return "std_logic_vector", None, direction, None, None, t
        if (direction == "downto" and left < right) or (direction == "to" and left > right):
            raise VhdlParseError(f"Null/inverted std_logic_vector range: {t}")
        width = abs(left - right) + 1
        return "std_logic_vector", width, direction, min(left, right), max(left, right), t

    if re.fullmatch(r"(?:ieee\.std_logic_1164\.)?std_logic_vector", tl):
        return "std_logic_vector", None, "", None, None, t

    m_int = _INT_RANGE_RE.match(t)
    if m_int:
        base_kind = m_int.group(1).lower()
        base_lo, base_hi = _BASE_INT_BOUNDS[base_kind]
        if m_int.group(2) is None:
            return base_kind, None, "", base_lo, base_hi, t
        a_s, direction, b_s = m_int.group(2), m_int.group(3).lower(), m_int.group(4)
        a = eval_vhdl_int(a_s, env)
        b = eval_vhdl_int(b_s, env)
        if (direction == "to" and a > b) or (direction == "downto" and a < b):
            raise VhdlParseError(f"Null/inverted range in generic type: {t}")
        lo, hi = min(a, b), max(a, b)
        if lo < base_lo or hi > base_hi:
            raise VhdlParseError(f"Range {lo}..{hi} exceeds {base_kind} bounds ({base_lo}..{base_hi}) in: {t}")
        return base_kind, None, direction, lo, hi, t

    return "other", None, "", None, None, t


def _parse_generics(clause: str, env: Mapping[str, Any]) -> List[Generic]:
    generics: List[Generic] = []
    for raw_item in _split_top(clause, ";"):
        item = raw_item.strip()
        if not item:
            continue
        item = re.sub(r"^constant\s+", "", item, flags=re.IGNORECASE)
        names_part, rhs = _split_first_colon(item)
        type_part, default_part = _split_first_assign(rhs)
        names = [n.strip() for n in names_part.split(",")]
        if not names or not all(_IDENT_RE.match(n) for n in names):
            raise VhdlParseError(f"Invalid generic identifier(s): {names_part.strip()[:60]}")
        kind, width, direction, rlo, rhi, type_text = _parse_generic_type(type_part, env)
        default = _norm_ws(default_part) if default_part is not None else None
        for name in names:
            generics.append(
                Generic(
                    name=name,
                    kind=kind,
                    type_text=type_text,
                    width=width,
                    direction=direction,
                    range_low=rlo,
                    range_high=rhi,
                    default=default,
                )
            )
    return generics


def _parse_ports(clause: str) -> List[Port]:
    ports: List[Port] = []
    for raw_item in _split_top(clause, ";"):
        item = raw_item.strip()
        if not item:
            continue
        m = _PORT_ITEM_RE.match(item)
        if not m:
            raise VhdlParseError(f"Cannot parse VHDL port declaration: {item[:60]}")
        names = [n.strip() for n in m.group(1).split(",")]
        if not names or not all(_IDENT_RE.match(n) for n in names):
            raise VhdlParseError(f"Invalid port identifier(s): {m.group(1).strip()[:60]}")
        direction = m.group(2).lower()
        type_part, _ = _split_first_assign(m.group(3))
        type_text = _norm_ws(type_part)
        for name in names:
            ports.append(Port(name=name, direction=direction, type_text=type_text))
    return ports


def _collect_constants(clean_text: str) -> Dict[str, str]:
    """Collect constant declarations outside architecture bodies."""
    arch_positions = [m.start() for m in _ARCH_START_RE.finditer(clean_text)]
    cutoff = arch_positions[0] if arch_positions else len(clean_text)
    env: Dict[str, str] = {}
    for m in _CONST_DECL_RE.finditer(clean_text[:cutoff]):
        env[m.group(1).lower()] = m.group(2).strip()
    return env


def parse_entities(text: str, constants: Optional[Mapping[str, Any]] = None) -> List[Entity]:
    """Parse all VHDL entities in ``text``."""
    clean = strip_comments(text)
    env = _collect_constants(clean)
    if constants:
        for k, v in constants.items():
            env[str(k).lower()] = v

    entities: List[Entity] = []
    for em in _ENTITY_START_RE.finditer(clean):
        ename = em.group(1)
        end_idx = _find_entity_end(clean, em.end())
        body = clean[em.end() : end_idx]

        # Collect any entity-declarative constants outside generic/port clauses as well
        local_env = dict(env)
        for cm in _CONST_DECL_RE.finditer(body):
            local_env.setdefault(cm.group(1).lower(), cm.group(2).strip())

        g_clause = _extract_clause(body, _GENERIC_KW_RE)
        p_clause = _extract_clause(body, _PORT_KW_RE)
        generics = _parse_generics(g_clause, local_env) if g_clause is not None else []
        ports = _parse_ports(p_clause) if p_clause is not None else []
        entities.append(Entity(name=ename, generics=generics, ports=ports))
    return entities


def parse_entity(text: str, name: Optional[str] = None, constants: Optional[Mapping[str, Any]] = None) -> Entity:
    """Parse one VHDL entity (matching ``name`` case-insensitively when given)."""
    entities = parse_entities(text, constants=constants)
    if not entities:
        raise VhdlParseError("No VHDL entity found" + (f": {name}" if name else ""))
    if name is None:
        return entities[0]
    low = name.lower()
    for ent in entities:
        if ent.name.lower() == low:
            return ent
    raise VhdlParseError(f"VHDL entity not found: {name}")


def parse_entity_file(path: str, name: Optional[str] = None, constants: Optional[Mapping[str, Any]] = None) -> Entity:
    """Read a VHDL file and parse an entity from it."""
    with open(path, encoding="utf-8", errors="replace") as fh:
        return parse_entity(fh.read(), name=name, constants=constants)


# =============================================================================
# Verilog parameter value -> typed VHDL literal conversion
# =============================================================================
def parse_verilog_value(raw: Any) -> Tuple[int, Optional[int], bool]:
    """Parse a Verilog/Python parameter value into ``(int_value, explicit_width_or_None, is_bool)``."""
    if isinstance(raw, bool):
        return (1 if raw else 0), 1, True
    if isinstance(raw, int):
        return raw, None, False
    if not isinstance(raw, str):
        raise VhdlValueError(f"Unsupported parameter value type {type(raw).__name__}: {raw!r}")

    s = raw.strip()
    if not s:
        raise VhdlValueError("Empty parameter value")

    low = s.lower()
    if low == "true":
        return 1, 1, True
    if low == "false":
        return 0, 1, True

    m = _V_SIZED_RE.match(s)
    if m:
        sign, w_str, _signed, base_ch, digits_raw = m.groups()
        width = int(w_str.replace("_", ""))
        if width <= 0:
            raise VhdlValueError(f"Invalid zero-width Verilog literal: {raw!r}")
        digits = digits_raw.replace("_", "")
        radix = {"b": 2, "o": 8, "d": 10, "h": 16}[base_ch.lower()]
        try:
            val = int(digits, radix)
        except ValueError as exc:
            raise VhdlValueError(f"Invalid digits in Verilog literal: {raw!r}") from exc
        if val >= (1 << width):
            raise VhdlValueError(f"Value {raw!r} does not fit in {width} bits")
        if sign == "-":
            val = -val
        return val, width, False

    m = _V_UNSIZED_RE.match(s)
    if m:
        sign, _signed, base_ch, digits_raw = m.groups()
        digits = digits_raw.replace("_", "")
        radix = {"b": 2, "o": 8, "d": 10, "h": 16}[base_ch.lower()]
        try:
            val = int(digits, radix)
        except ValueError as exc:
            raise VhdlValueError(f"Invalid digits in Verilog literal: {raw!r}") from exc
        if sign == "-":
            val = -val
        return val, None, False

    m = _HEX_0X_RE.match(s)
    if m:
        sign, digits_raw = m.groups()
        val = int(digits_raw.replace("_", ""), 16)
        if sign == "-":
            val = -val
        return val, None, False

    m = _DEC_INT_RE.match(s)
    if m:
        sign, digits_raw = m.groups()
        val = int(digits_raw.replace("_", ""), 10)
        if sign == "-":
            val = -val
        return val, None, False

    m = _VHDL_HEX_RE.match(s)
    if m:
        digits = m.group(1).replace("_", "")
        return int(digits, 16), len(digits) * 4, False

    m = _VHDL_BIN_RE.match(s)
    if m:
        bits = m.group(1).replace("_", "")
        return int(bits, 2), len(bits), False

    m = _VHDL_OCT_RE.match(s)
    if m:
        digits = m.group(1).replace("_", "")
        return int(digits, 8), len(digits) * 3, False

    m = _VHDL_STR_BITS_RE.match(s)
    if m:
        bits = m.group(1)
        return int(bits, 2), len(bits), False

    m = _VHDL_CHAR_BIT_RE.match(s)
    if m:
        return int(m.group(1), 2), 1, False

    raise VhdlValueError(f"Cannot parse parameter value: {raw!r}")


def to_vhdl_literal(raw: Any, generic: Generic) -> str:
    """Convert a Verilog-style or Python parameter value to a VHDL-93 literal for ``generic``."""
    val, src_width, is_bool = parse_verilog_value(raw)

    if generic.kind == "std_logic_vector":
        if generic.width is None or generic.width <= 0:
            raise VhdlValueError(
                f"{generic.name}: cannot convert value {raw!r} because width of '{generic.type_text}' is unknown"
            )
        if is_bool:
            raise VhdlValueError(f"{generic.name}: boolean value {raw!r} is not valid for {generic.type_text}")
        if val < 0:
            raise VhdlValueError(f"{generic.name}: negative value {raw!r} is not valid for {generic.type_text}")
        if src_width is not None and src_width != generic.width:
            raise VhdlValueError(
                f"{generic.name}: width mismatch, got {src_width}-bit value {raw!r} for {generic.width}-bit {generic.type_text}"
            )
        if val >= (1 << generic.width):
            raise VhdlValueError(
                f"{generic.name}: value {raw!r} ({val}) overflows {generic.width}-bit {generic.type_text}"
            )
        if generic.width % 4 == 0:
            return f'x"{val:0{generic.width // 4}X}"'
        return f'"{val:0{generic.width}b}"'

    if generic.kind == "boolean":
        if src_width is not None and src_width != 1:
            raise VhdlValueError(
                f"{generic.name}: width mismatch, got {src_width}-bit value {raw!r} for boolean"
            )
        if val not in (0, 1):
            raise VhdlValueError(f"{generic.name}: value {raw!r} out of range for boolean (expected 0/1 or true/false)")
        return "true" if val == 1 else "false"

    if generic.kind in ("integer", "natural", "positive"):
        if is_bool:
            raise VhdlValueError(f"{generic.name}: boolean value {raw!r} is not valid for {generic.type_text}")
        if generic.range_low is not None and val < generic.range_low:
            raise VhdlValueError(
                f"{generic.name}: value {val} (from {raw!r}) below minimum {generic.range_low} ({generic.type_text})"
            )
        if generic.range_high is not None and val > generic.range_high:
            raise VhdlValueError(
                f"{generic.name}: value {val} (from {raw!r}) above maximum {generic.range_high} ({generic.type_text})"
            )
        return str(val)

    if generic.kind == "std_logic":
        if is_bool or (src_width is not None and src_width != 1) or val not in (0, 1):
            raise VhdlValueError(f"{generic.name}: value {raw!r} is not valid for std_logic")
        return "'1'" if val == 1 else "'0'"

    raise VhdlValueError(f"{generic.name}: unsupported VHDL generic type '{generic.type_text}'")


# =============================================================================
# Generic map, instantiation & wrapper emission
# =============================================================================
def generic_map_entries(entity: Entity, params: Optional[Mapping[str, Any]]) -> List[Tuple[str, str]]:
    """Return ``[(generic_name, vhdl_literal)]`` in ``entity.generics`` declaration order."""
    if not params:
        return []
    by_low = {g.name.lower(): g for g in entity.generics}
    given: Dict[str, Any] = {}
    unknown: List[str] = []
    for k, v in params.items():
        low = str(k).lower()
        if low not in by_low:
            unknown.append(str(k))
        else:
            given[low] = v
    if unknown:
        raise VhdlValueError(f"{entity.name}: unknown generic(s): {', '.join(sorted(unknown))}")

    entries: List[Tuple[str, str]] = []
    for g in entity.generics:
        low = g.name.lower()
        if low in given:
            entries.append((g.name, to_vhdl_literal(given[low], g)))
    return entries


def format_generic_map(entity: Entity, params: Optional[Mapping[str, Any]], indent: str = "        ") -> str:
    """Format a VHDL-93 ``generic map (...)`` clause for ``entity`` and ``params``."""
    entries = generic_map_entries(entity, params)
    if not entries:
        return ""
    w = max(len(name) for name, _ in entries)
    inner = indent + "    "
    lines = [f"{indent}generic map ("]
    for idx, (name, lit) in enumerate(entries):
        comma = "," if idx < len(entries) - 1 else ""
        lines.append(f"{inner}{name:<{w}} => {lit}{comma}")
    lines.append(f"{indent})")
    return "\n".join(lines)


def gen_vhdl_inst(
    entity: Entity,
    inst_name: str,
    params: Optional[Mapping[str, Any]] = None,
    port_map: Optional[Mapping[str, str]] = None,
    library: str = "work",
    indent: str = "    ",
) -> str:
    """Emit a VHDL-93 direct entity instantiation with typed ``generic map`` and ``port map``."""
    pmap = {str(k).lower(): str(v) for k, v in (port_map or {}).items()}
    lines = [f"{indent}{inst_name} : entity {library}.{entity.name}"]
    gmap = format_generic_map(entity, params, indent=indent + "    ")
    if gmap:
        lines.append(gmap)
    if entity.ports:
        pw = max(len(p.name) for p in entity.ports)
        inner = indent + "        "
        lines.append(f"{indent}    port map (")
        for idx, port in enumerate(entity.ports):
            sig = pmap.get(port.name.lower(), port.name)
            comma = "," if idx < len(entity.ports) - 1 else ""
            lines.append(f"{inner}{port.name:<{pw}} => {sig}{comma}")
        lines.append(f"{indent}    );")
    else:
        lines[-1] += ";"
    return "\n".join(lines)


def _ascii_comment(text: str) -> str:
    """Sanitize comment text to strict 7-bit ASCII for VHDL-93 compatibility."""
    if not text:
        return ""
    repl = {
        "µ": "u", "μ": "u", "–": "-", "—": "-", "→": "->", "✗": "no", "✓": "yes",
        "ç": "c", "Ç": "C", "ğ": "g", "Ğ": "G", "ı": "i", "İ": "I",
        "ö": "o", "Ö": "O", "ş": "s", "Ş": "S", "ü": "u", "Ü": "U",
    }
    for src, dst in repl.items():
        text = text.replace(src, dst)
    return text.encode("ascii", errors="replace").decode("ascii").replace("\n", " ").strip()


def _numeric_generic_env(entity: Entity, params: Optional[Mapping[str, Any]]) -> Dict[str, int]:
    """Integer generic values (overrides plus defaults) for resolving port vector bounds."""
    given = {str(k).lower(): v for k, v in (params or {}).items()}
    env: Dict[str, int] = {}
    for g in entity.generics:
        if g.kind not in ("integer", "natural", "positive"):
            continue
        low = g.name.lower()
        if low in given:
            env[low] = parse_verilog_value(given[low])[0]
        elif g.default is not None:
            try:
                env[low] = eval_vhdl_int(g.default, env)
            except VhdlParseError:
                pass
    return env


def _resolve_port_type(type_text: str, env: Mapping[str, int]) -> str:
    if not env:
        return type_text
    m = _SLV_RANGE_RE.match(type_text)
    if not m:
        return type_text
    left_s, direction, right_s = m.group(1), m.group(2).lower(), m.group(3)
    try:
        left = eval_vhdl_int(left_s, env)
        right = eval_vhdl_int(right_s, env)
    except VhdlParseError:
        return type_text
    return f"std_logic_vector({left} {direction} {right})"


def gen_vhdl_wrapper(
    entity: Entity,
    wrapper_name: str,
    params: Optional[Mapping[str, Any]] = None,
    summary: str = "",
    library: str = "work",
    inst_name: str = "u_core",
) -> str:
    """Emit a parameterless VHDL-93 wrapper entity instantiating ``entity`` with a ``generic map``."""
    entries = generic_map_entries(entity, params)
    num_env = _numeric_generic_env(entity, params)
    lines = [
        "--------------------------------------------------------------------------------",
        f"-- Entity      : {wrapper_name}",
        "-- Standard    : VHDL-93",
        f"-- Description : Generated instance wrapper around {library}.{entity.name}",
    ]
    clean_sum = _ascii_comment(summary)
    if clean_sum:
        lines.append(f"-- Settings    : {clean_sum}")
    if entries:
        lines.append("-- Generics    :")
        gw = max(len(k) for k, _ in entries)
        for k, lit in entries:
            lines.append(f"--   {k:<{gw}} => {lit}")
    lines += [
        "--------------------------------------------------------------------------------",
        "library ieee;",
        "use ieee.std_logic_1164.all;",
        "",
        f"entity {wrapper_name} is",
    ]
    if entity.ports:
        pw = max(len(p.name) for p in entity.ports)
        dw = max(len(p.direction) for p in entity.ports)
        lines.append("    port (")
        for idx, port in enumerate(entity.ports):
            ptype = _resolve_port_type(port.type_text, num_env)
            semi = ";" if idx < len(entity.ports) - 1 else ""
            lines.append(f"        {port.name:<{pw}} : {port.direction:<{dw}} {ptype}{semi}")
        lines.append("    );")
    lines += [
        f"end entity {wrapper_name};",
        "",
        f"architecture rtl of {wrapper_name} is",
        "begin",
        "",
        gen_vhdl_inst(entity, inst_name, params=params, library=library, indent="    "),
        "",
        "end architecture rtl;",
        "",
    ]
    return "\n".join(lines)


_PACK_REQ_FIELDS = (
    ("AWADDR", 32), ("AWPROT", 3), ("AWVALID", 1),
    ("WDATA", 32), ("WSTRB", 4), ("WVALID", 1), ("BREADY", 1),
    ("ARADDR", 32), ("ARPROT", 3), ("ARVALID", 1), ("RREADY", 1),
)
_PACK_RSP_FIELDS = (
    ("AWREADY", 1), ("WREADY", 1), ("BRESP", 2), ("BVALID", 1),
    ("ARREADY", 1), ("RDATA", 32), ("RRESP", 2), ("RVALID", 1),
)
_PACK_REQ_SIGS = {n for n, _ in _PACK_REQ_FIELDS}
_PACK_RSP_SIGS = {n for n, _ in _PACK_RSP_FIELDS}
_PACK_REQ_W = sum(w for _, w in _PACK_REQ_FIELDS)  # 111
_PACK_RSP_W = sum(w for _, w in _PACK_RSP_FIELDS)  # 41
_PACK_NAME = {"S": "SLAVE_AXI", "M": "MASTER_AXI"}


def axi_groups(entity: Entity) -> List[str]:
    """Return AXI4-Lite port prefixes ('S' and/or 'M') present on ``entity``."""
    names = {p.name.upper() for p in entity.ports}
    out: List[str] = []
    for pre in ("S", "M"):
        if f"{pre}_AXI_AWVALID" in names and f"{pre}_AXI_ARVALID" in names:
            out.append(pre)
    return out


def _pack_generic_decl(g: Generic) -> str:
    """Format a forwarded generic declaration for a packed VHDL-93 wrapper."""
    type_text = g.type_text
    default = g.default
    if g.name.upper() == "C_AXI_ADDR_WIDTH" and g.kind in ("integer", "natural", "positive"):
        lo = max(g.range_low, 1) if g.range_low is not None else 1
        hi = min(g.range_high, 32) if g.range_high is not None else 32
        type_text = f"{g.kind} range {lo} to {hi}"
        if default is not None:
            try:
                dv = eval_vhdl_int(default)
                if dv > hi:
                    default = str(hi)
            except VhdlParseError:
                pass
    decl = f"{g.name} : {type_text}"
    if default is not None:
        decl += f" := {default}"
    return decl


def _addr_slice_expr(type_text: str, base_bit: int) -> Optional[str]:
    """Return ``(msb downto base_bit)`` for slicing a 32-bit packed address to ``type_text``."""
    m = _SLV_RANGE_RE.match(type_text.strip())
    if not m or m.group(2).lower() != "downto":
        return None
    hi_s = m.group(1).strip()
    lo_s = m.group(3).strip()
    if lo_s != "0":
        return None
    try:
        hi_v = eval_vhdl_int(hi_s)
        return f"({base_bit + hi_v} downto {base_bit})"
    except VhdlParseError:
        return f"({base_bit} + {hi_s} downto {base_bit})"


def gen_vhdl_pack_wrapper(
    entity: Entity,
    wrapper_name: Optional[str] = None,
    params: Optional[Mapping[str, Any]] = None,
    summary: str = "",
    library: str = "work",
    inst_name: str = "u_core",
) -> str:
    """Emit a VHDL-93 wrapper with packed REQ/RSP AXI4-Lite ports around ``entity``.

    When ``params`` is ``None``, non-data-width generics are passed through on the wrapper
    (clamping ``C_AXI_ADDR_WIDTH`` to at most 32 and fixing ``C_AXI_DATA_WIDTH => 32``).
    When ``params`` is given, the specified generic values are fixed in the inner
    ``generic map`` and omitted from the wrapper's generic list.
    """
    wrapper = wrapper_name or f"{entity.name}_pk"
    groups = axi_groups(entity)
    if not groups:
        raise VhdlParseError(f"{entity.name}: no S_AXI_* or M_AXI_* AXI4-Lite port group found")

    axi_port_names = {f"{g}_AXI_{s}" for g in groups for s in (_PACK_REQ_SIGS | _PACK_RSP_SIGS)}
    ports_by_upper = {p.name.upper(): p for p in entity.ports}

    fixed_entries = generic_map_entries(entity, params) if params is not None else []
    fixed_low = {k.lower(): lit for k, lit in fixed_entries}
    all_num = _numeric_generic_env(entity, params)
    num_env = {k: v for k, v in all_num.items() if k in fixed_low}
    if any(g.name.lower() == "c_axi_data_width" for g in entity.generics):
        num_env.setdefault("c_axi_data_width", 32)

    forwarded: List[Generic] = []
    gmap_pairs: List[Tuple[str, str]] = []
    for g in entity.generics:
        gl = g.name.lower()
        if gl in fixed_low:
            gmap_pairs.append((g.name, fixed_low[gl]))
        elif gl == "c_axi_data_width":
            gmap_pairs.append((g.name, "32"))
        else:
            forwarded.append(g)
            gmap_pairs.append((g.name, g.name))

    lines = [
        "--------------------------------------------------------------------------------",
        f"-- Entity      : {wrapper}",
        "-- Standard    : VHDL-93",
        f"-- Description : Packed AXI4-Lite wrapper around {library}.{entity.name}",
    ]
    clean_sum = _ascii_comment(summary)
    if clean_sum:
        lines.append(f"-- Settings    : {clean_sum}")
    if fixed_entries:
        lines.append("-- Generics    :")
        gw = max(len(k) for k, _ in fixed_entries)
        for k, lit in fixed_entries:
            lines.append(f"--   {k:<{gw}} => {lit}")
    lines += [
        "-- Packed layout:",
        "--   REQ [110:0] = AWADDR[110:79] AWPROT[78:76] AWVALID[75] WDATA[74:43]",
        "--                 WSTRB[42:39] WVALID[38] BREADY[37] ARADDR[36:5] ARPROT[4:2]",
        "--                 ARVALID[1] RREADY[0]",
        "--   RSP [40:0]  = AWREADY[40] WREADY[39] BRESP[38:37] BVALID[36] ARREADY[35]",
        "--                 RDATA[34:3] RRESP[2:1] RVALID[0]",
        "--------------------------------------------------------------------------------",
        "library ieee;",
        "use ieee.std_logic_1164.all;",
        "",
        f"entity {wrapper} is",
    ]
    if forwarded:
        lines.append("    generic (")
        decls = [_pack_generic_decl(g) for g in forwarded]
        for idx, decl in enumerate(decls):
            semi = ";" if idx < len(decls) - 1 else ""
            lines.append(f"        {decl}{semi}")
        lines.append("    );")

    out_ports: List[Tuple[str, str, str]] = []
    for p in entity.ports:
        if p.name.upper() in axi_port_names:
            continue
        out_ports.append((p.name, p.direction, _resolve_port_type(p.type_text, num_env)))
    for g in groups:
        pname = _PACK_NAME[g]
        if g == "S":
            out_ports.append((f"{pname}_REQ", "in", f"std_logic_vector({_PACK_REQ_W - 1} downto 0)"))
            out_ports.append((f"{pname}_RSP", "out", f"std_logic_vector({_PACK_RSP_W - 1} downto 0)"))
        else:
            out_ports.append((f"{pname}_REQ", "out", f"std_logic_vector({_PACK_REQ_W - 1} downto 0)"))
            out_ports.append((f"{pname}_RSP", "in", f"std_logic_vector({_PACK_RSP_W - 1} downto 0)"))

    pw = max(len(n) for n, _, _ in out_ports)
    dw = max(len(d) for _, d, _ in out_ports)
    lines.append("    port (")
    for idx, (pname, pdir, ptype) in enumerate(out_ports):
        semi = ";" if idx < len(out_ports) - 1 else ""
        lines.append(f"        {pname:<{pw}} : {pdir:<{dw}} {ptype}{semi}")
    lines += [
        "    );",
        f"end entity {wrapper};",
        "",
        f"architecture rtl of {wrapper} is",
        "",
    ]

    # Precompute packed REQ/RSP field bit offsets
    req_pos = _PACK_REQ_W
    req_offsets: Dict[str, Tuple[int, int]] = {}
    for fn, fw in _PACK_REQ_FIELDS:
        req_offsets[fn] = (req_pos - 1, req_pos - fw)
        req_pos -= fw

    rsp_pos = _PACK_RSP_W
    rsp_offsets: Dict[str, Tuple[int, int]] = {}
    for fn, fw in _PACK_RSP_FIELDS:
        rsp_offsets[fn] = (rsp_pos - 1, rsp_pos - fw)
        rsp_pos -= fw

    sig_decls: List[str] = []
    stmts: List[str] = []
    port_map_pairs: List[Tuple[str, str]] = []

    core_sigs: Dict[str, str] = {}
    for g in groups:
        pre = g.lower() + "_"
        pname = _PACK_NAME[g]
        all_fields = _PACK_REQ_FIELDS + _PACK_RSP_FIELDS
        for fn, fw in all_fields:
            up = f"{g}_AXI_{fn}"
            core_p = ports_by_upper.get(up)
            sname = f"{pre}{fn.lower()}"
            if core_p is not None:
                ptype = _resolve_port_type(core_p.type_text, num_env)
                sig_decls.append(f"    signal {sname:<12} : {ptype};")
                core_sigs[up] = sname
            elif (g == "S" and fn in _PACK_RSP_SIGS) or (g == "M" and fn in _PACK_REQ_SIGS):
                # Output field on packed interface not driven by core -> constant default
                stype = "std_logic" if fw == 1 else f"std_logic_vector({fw - 1} downto 0)"
                sig_decls.append(f"    signal {sname:<12} : {stype};")

        stmts.append(f"    -- {pname}: packed <-> {g}_AXI_*")
        if g == "S":
            for fn, fw in _PACK_REQ_FIELDS:
                up = f"{g}_AXI_{fn}"
                if up not in core_sigs:
                    continue
                sname = core_sigs[up]
                msb, lsb = req_offsets[fn]
                if fw == 1:
                    stmts.append(f"    {sname:<12} <= {pname}_REQ({msb});")
                elif fn in ("AWADDR", "ARADDR"):
                    slc = _addr_slice_expr(_resolve_port_type(ports_by_upper[up].type_text, num_env), lsb)
                    slc = slc or f"({msb} downto {lsb})"
                    stmts.append(f"    {sname:<12} <= {pname}_REQ{slc};")
                else:
                    stmts.append(f"    {sname:<12} <= {pname}_REQ({msb} downto {lsb});")

            rsp_parts = []
            for fn, fw in _PACK_RSP_FIELDS:
                up = f"{g}_AXI_{fn}"
                sname = f"{pre}{fn.lower()}"
                if up not in core_sigs:
                    default_val = '"00"' if fn in ("BRESP", "RRESP") else ("'0'" if fw == 1 else f'"{ "0" * fw }"')
                    stmts.append(f"    {sname:<12} <= {default_val};")
                rsp_parts.append(sname)
            stmts.append(f"    {pname}_RSP <= " + " & ".join(rsp_parts) + ";")
        else:
            req_parts = []
            for fn, fw in _PACK_REQ_FIELDS:
                up = f"{g}_AXI_{fn}"
                sname = f"{pre}{fn.lower()}"
                if up not in core_sigs:
                    default_val = '"1111"' if fn == "WSTRB" else ("'0'" if fw == 1 else f'"{ "0" * fw }"')
                    stmts.append(f"    {sname:<12} <= {default_val};")
                    req_parts.append(sname)
                elif fn in ("AWADDR", "ARADDR"):
                    ptype = _resolve_port_type(ports_by_upper[up].type_text, num_env)
                    m_slv = _SLV_RANGE_RE.match(ptype.strip())
                    full32 = m_slv is not None and m_slv.group(1).strip() == "31" and m_slv.group(3).strip() == "0"
                    if full32:
                        req_parts.append(sname)
                    else:
                        ext_sig = f"{sname}_32"
                        sig_decls.append(f"    signal {ext_sig:<12} : std_logic_vector(31 downto 0);")
                        stmts.append(f"    {sname}_pad : process ({sname})")
                        stmts.append("    begin")
                        stmts.append(f"        {ext_sig} <= (others => '0');")
                        stmts.append(f"        {ext_sig}({sname}'range) <= {sname};")
                        stmts.append(f"    end process {sname}_pad;")
                        req_parts.append(ext_sig)
                else:
                    req_parts.append(sname)
            stmts.append(f"    {pname}_REQ <= " + " & ".join(req_parts) + ";")

            for fn, fw in _PACK_RSP_FIELDS:
                up = f"{g}_AXI_{fn}"
                if up not in core_sigs:
                    continue
                sname = core_sigs[up]
                msb, lsb = rsp_offsets[fn]
                if fw == 1:
                    stmts.append(f"    {sname:<12} <= {pname}_RSP({msb});")
                else:
                    stmts.append(f"    {sname:<12} <= {pname}_RSP({msb} downto {lsb});")
        stmts.append("")

    for p in entity.ports:
        up = p.name.upper()
        port_map_pairs.append((p.name, core_sigs.get(up, p.name)))

    lines.extend(sig_decls)
    lines.extend(["", "begin", ""])
    lines.extend(stmts)

    lines.append(f"    {inst_name} : entity {library}.{entity.name}")
    if gmap_pairs:
        gw = max(len(g) for g, _ in gmap_pairs)
        lines.append("        generic map (")
        for idx, (gname, expr) in enumerate(gmap_pairs):
            comma = "," if idx < len(gmap_pairs) - 1 else ""
            lines.append(f"            {gname:<{gw}} => {expr}{comma}")
        lines.append("        )")
    pm_w = max(len(p) for p, _ in port_map_pairs)
    lines.append("        port map (")
    for idx, (pname, sname) in enumerate(port_map_pairs):
        comma = "," if idx < len(port_map_pairs) - 1 else ""
        lines.append(f"            {pname:<{pm_w}} => {sname}{comma}")
    lines += [
        "        );",
        "",
        "end architecture rtl;",
        "",
    ]
    return "\n".join(lines)

