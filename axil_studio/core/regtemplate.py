"""Register map templates: a register map whose shape depends on the IP instance's configuration.

Owner decision (2026-12-17, HDL Generator model): AXIL Studio generates the AXI4-Lite side of every IP
from its register map, so a register map that depends on the configuration (number of channels, bit
widths ...) is resolved here, per IP instance, before the VHDL wrapper is generated; the same values
go to the IP core's generics. This follows SystemRDL 2.0 parameterized components, which are
elaborated before HDL generation (as PeakRDL does): the generated wrapper is a plain register block.

A template is a register spec (the format axilgen.ModuleSpec reads) with these optional additions:

    "parameters": [ {"name": "N_CH", "min": 1, "max": 8, "default": 4, "desc": "...",
                     "type": "int" | "bool"} ... ]

    register keys:
        "if":     expression; the register is left out when it is false
        "count":  expression; the register is repeated count times (an array), the copies at
                  offset + i * stride; "{i}" in the name / desc is the index (else the index is appended)
        "stride": expression, bytes between two copies (default: 4 * the register's words)
    field keys:
        "if":     expression; the field is left out when it is false
    numbers of a register or a field (offset, lsb, width, reset, regwidth, mementries, incrvalue,
    decrvalue, incrthreshold, decrthreshold) may be expressions; so may "{name}" parts of names and
    descriptions ("{i}", "{N_CH}").

Expressions are integer Python syntax over the parameters (and i inside an array): numbers (0x..),
+ - * // % << >> & | ^ ~, comparisons, and / or / not, a if c else b, min(), max(). A bool parameter
is 1 / 0.

A register spec without these keys is a template with no parameters: elaborate() returns it unchanged.
"""

import ast
import copy
import re

from .axilgen import ModuleSpec, SpecError
from axil_studio.i18n import tr

# keys of a template that are not part of the plain register map (the IP definition keys: ipwrap.py)
TEMPLATE_KEYS = ("parameters", "derived", "checks", "core", "pins", "connect", "blocks", "generate", "top", "cores", "open")
REG_NUMBERS = ("offset", "regwidth", "mementries")
FIELD_NUMBERS = ("lsb", "width", "reset", "incrvalue", "decrvalue", "incrthreshold", "decrthreshold")
PARAM_TYPES = ("int", "bool")

_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_BRACES = re.compile(r"\{([^{}]+)\}")
_BINOPS = (ast.Add, ast.Sub, ast.Mult, ast.FloorDiv, ast.Mod, ast.LShift, ast.RShift, ast.BitAnd, ast.BitOr,
           ast.BitXor)
_FUNCS = {"min": min, "max": max}


# ============================================================================ expressions
def evaluate(expr, names, where=""):
    """Integer value of `expr` (an int, a number string such as "0x1F", or an expression over `names`)."""
    if isinstance(expr, bool):
        return int(expr)
    if isinstance(expr, int):
        return expr
    if not isinstance(expr, str) or not expr.strip():
        raise SpecError(tr("{0}: expected a number or an expression, not {1!r}").format(where, expr))
    try:
        tree = ast.parse(expr.strip(), mode="eval")
    except SyntaxError:
        raise SpecError(tr("{0}: not a valid expression: {1}").format(where, expr)) from None
    return int(_eval(tree.body, names, where, expr))


def _eval(n, names, where, expr):
    def bad():
        raise SpecError(tr("{0}: not allowed in an expression: {1}").format(where, expr))
    if isinstance(n, ast.Constant):
        if isinstance(n.value, bool) or not isinstance(n.value, int):
            bad()
        return n.value
    if isinstance(n, ast.Name):
        if n.id not in names:
            raise SpecError(tr("{0}: unknown parameter '{1}' in {2}").format(where, n.id, expr))
        return names[n.id]
    if isinstance(n, ast.UnaryOp):
        v = _eval(n.operand, names, where, expr)
        if isinstance(n.op, ast.USub):
            return -v
        if isinstance(n.op, ast.UAdd):
            return v
        if isinstance(n.op, ast.Invert):
            return ~v
        if isinstance(n.op, ast.Not):
            return int(not v)
        bad()
    if isinstance(n, ast.BinOp) and isinstance(n.op, _BINOPS):
        a, b = _eval(n.left, names, where, expr), _eval(n.right, names, where, expr)
        if isinstance(n.op, (ast.FloorDiv, ast.Mod)) and b == 0:
            raise SpecError(tr("{0}: division by zero in {1}").format(where, expr))
        if isinstance(n.op, (ast.LShift, ast.RShift)) and not 0 <= b <= 1024:
            bad()
        return _binop(n.op, a, b)
    if isinstance(n, ast.BoolOp):
        vals = [_eval(v, names, where, expr) for v in n.values]
        return int(all(vals)) if isinstance(n.op, ast.And) else int(any(vals))
    if isinstance(n, ast.Compare):
        left = _eval(n.left, names, where, expr)
        for op, comp in zip(n.ops, n.comparators):
            right = _eval(comp, names, where, expr)
            ok = {ast.Eq: left == right, ast.NotEq: left != right, ast.Lt: left < right,
                  ast.LtE: left <= right, ast.Gt: left > right, ast.GtE: left >= right}.get(type(op))
            if ok is None:
                bad()
            if not ok:
                return 0
            left = right
        return 1
    if isinstance(n, ast.IfExp):
        return _eval(n.body if _eval(n.test, names, where, expr) else n.orelse, names, where, expr)
    if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in _FUNCS and not n.keywords \
            and n.args:
        return _FUNCS[n.func.id](*(_eval(a, names, where, expr) for a in n.args))
    bad()


def _binop(op, a, b):
    if isinstance(op, ast.Add):
        return a + b
    if isinstance(op, ast.Sub):
        return a - b
    if isinstance(op, ast.Mult):
        return a * b
    if isinstance(op, ast.FloorDiv):
        return a // b
    if isinstance(op, ast.Mod):
        return a % b
    if isinstance(op, ast.LShift):
        return a << b
    if isinstance(op, ast.RShift):
        return a >> b
    if isinstance(op, ast.BitAnd):
        return a & b
    if isinstance(op, ast.BitOr):
        return a | b
    return a ^ b


def substitute(text, names, where=""):
    """`text` with every "{expr}" replaced by its value."""
    if not isinstance(text, str) or "{" not in text:
        return text
    return _BRACES.sub(lambda m: str(evaluate(m.group(1), names, where)), text)


# ============================================================================ parameters
def has_register_formulas(d):
    """True when any register or field uses conditional / array keys or non-numeric formulas."""
    for r in d.get("registers", []) or []:
        if "if" in r or "count" in r or any(isinstance(r.get(k), str) and not _is_number(r[k]) for k in REG_NUMBERS):
            return True
        for f in r.get("fields", []) or []:
            if "if" in f or any(isinstance(f.get(k), str) and not _is_number(f[k]) for k in FIELD_NUMBERS):
                return True
    return False


def is_template(d):
    """The register spec dict uses template keys (parameters, if, count, expressions)."""
    if d.get("parameters"):
        return True
    return has_register_formulas(d)


def _is_number(s):
    try:
        int(str(s), 0)
        return True
    except ValueError:
        return False


def parameters(d):
    """The template's parameters, checked: [{name, type, min, max, default, desc}]."""
    out, seen = [], set()
    for k, p in enumerate(d.get("parameters", []) or []):
        where = f"parameters[{k}]"
        if not isinstance(p, dict) or not _NAME.match(str(p.get("name", ""))):
            raise SpecError(tr("{0}: a parameter needs a name (letters, digits, _)").format(where))
        name = p["name"]
        if name in seen or name == "i":
            raise SpecError(tr("{0}: parameter name '{1}' used twice or reserved").format(where, name))
        seen.add(name)
        typ = p.get("type", "int")
        if typ not in PARAM_TYPES:
            raise SpecError(tr("{0}: parameter type must be one of {1}").format(name, ", ".join(PARAM_TYPES)))
        if typ == "bool":
            lo, hi = 0, 1
            default = int(bool(p.get("default", False)))
        else:
            lo, hi = evaluate(p.get("min", 0), {}, name + ".min"), evaluate(p.get("max", 0), {}, name + ".max")
            default = evaluate(p.get("default", lo), {}, name + ".default")
            if lo > hi:
                raise SpecError(tr("{0}: min {1} is above max {2}").format(name, lo, hi))
            if not lo <= default <= hi:
                raise SpecError(tr("{0}: default {1} is outside {2}..{3}").format(name, default, lo, hi))
        out.append({"name": name, "type": typ, "min": lo, "max": hi, "default": default,
                    "desc": str(p.get("desc", ""))})
    return out


def resolve_values(d, values=None):
    """{parameter: int} for `values` (the instance's settings) over the template's defaults; raises
    SpecError for an unknown parameter or a value outside its range."""
    params = parameters(d)
    known = {p["name"]: p for p in params}
    out = {p["name"]: p["default"] for p in params}
    for name, v in (values or {}).items():
        p = known.get(name)
        if p is None:
            raise SpecError(tr("Unknown register map parameter '{0}'").format(name))
        if p["type"] == "bool":
            if isinstance(v, str):
                if v.strip().lower() not in ("0", "1", "true", "false"):
                    raise SpecError(tr("{0}: expected true / false, not {1!r}").format(name, v))
                v = v.strip().lower() in ("1", "true")
            out[name] = int(bool(v))
            continue
        try:
            iv = v if isinstance(v, int) and not isinstance(v, bool) else int(str(v), 0)
        except ValueError:
            raise SpecError(tr("{0}: expected an integer, not {1!r}").format(name, v)) from None
        if not p["min"] <= iv <= p["max"]:
            raise SpecError(tr("{0}: {1} is outside {2}..{3}").format(name, iv, p["min"], p["max"]))
        out[name] = iv
    return out


# ============================================================================ elaboration
def elaborate_dict(d, values=None, module=None, extra=None):
    """(plain register spec dict, resolved values) of template `d` for the instance's `values`;
    `extra`: more names the expressions may use (derived values of an IP definition)."""
    vals = resolve_values(d, values)
    names = dict(vals, **(extra or {}))
    out = {k: copy.deepcopy(v) for k, v in d.items() if k not in TEMPLATE_KEYS}
    if module:
        out["module"] = module
    out["desc"] = substitute(out.get("desc", ""), names, "desc")
    regs = []
    for k, r in enumerate(d.get("registers", [])):
        where = f"registers[{k}] ({r.get('name', '?')})"
        if "if" in r and not evaluate(r["if"], names, where + ".if"):
            continue
        if "count" in r:
            n = evaluate(r["count"], names, where + ".count")
            if n < 0:
                raise SpecError(tr("{0}: count must not be negative").format(where))
            regs += [_reg(r, dict(names, i=i), where, i) for i in range(n)]
        else:
            regs.append(_reg(r, names, where, None))
    out["registers"] = regs
    return out, vals


def _reg(r, names, where, index):
    o = {k: copy.deepcopy(v) for k, v in r.items() if k not in ("if", "count", "stride")}
    for k in REG_NUMBERS:
        if k in o:
            o[k] = evaluate(o[k], names, f"{where}.{k}")
    if index is not None:
        words = max(1, o.get("regwidth", 32) // 32)
        stride = evaluate(r.get("stride", 4 * words), names, where + ".stride")
        o["offset"] = o.get("offset", 0) + index * stride
        if "{" not in str(r.get("name", "")):
            o["name"] = f"{r['name']}{index}"
    o["name"] = substitute(o.get("name", ""), names, where + ".name")
    o["desc"] = substitute(o.get("desc", ""), names, where + ".desc")
    for k in ("alias", "wbuffer_trigger", "rbuffer_trigger"):
        if isinstance(o.get(k), str):
            o[k] = substitute(o[k], names, f"{where}.{k}")
    fields = []
    for j, f in enumerate(r.get("fields", [])):
        fw = f"{where}.fields[{j}] ({f.get('name', '?')})"
        if "if" in f and not evaluate(f["if"], names, fw + ".if"):
            continue
        g = {k: copy.deepcopy(v) for k, v in f.items() if k != "if"}
        for k in FIELD_NUMBERS:
            if k in g and g[k] is not None:
                g[k] = evaluate(g[k], names, f"{fw}.{k}")
        for k in ("name", "desc", "enable", "mask", "swwe", "swwel"):
            if isinstance(g.get(k), str):
                g[k] = substitute(g[k], names, f"{fw}.{k}")
        fields.append(g)
    o["fields"] = fields
    return o


def elaborate(d, values=None, module=None, extra=None):
    """(ModuleSpec, resolved values): the plain register map of template `d` for one IP instance.
    The result is validated (SpecError lists the problems)."""
    plain, vals = elaborate_dict(d, values, module, extra)
    spec = ModuleSpec.from_dict(plain)
    errs = spec.validate()
    if errs:
        raise SpecError("; ".join(errs))
    return spec, vals
