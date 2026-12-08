"""Data types of values (the formats of AXIL Studio's register maps, axil_studio/core/numfmt.py),
for the block editor: a field's value is shown and typed in the field's data type.

The interface runs outside AXIL Studio and does not import it: this is the same behaviour for the
formats  hex  udec  sdec  bin  oct  bool  ascii  ufix<N>  sfix<N>  enum  ("" = auto: bool for
1-bit fields, hex otherwise). Errors are ValueError(template, *args); the caller translates the
template (blocks_ui) and formats it with the arguments.
"""

import math
import re

FORMATS = [("hex", "Hex"), ("udec", "Unsigned decimal"), ("sdec", "Signed decimal (2's complement)"),
           ("bin", "Binary"), ("oct", "Octal"), ("bool", "Boolean"), ("ascii", "ASCII character"),
           ("ufix", "Unsigned fixed point (Q)"), ("sfix", "Signed fixed point (Q)"), ("enum", "Value meaning (enum)")]
SHORT = {"hex": "hex", "udec": "uint", "sdec": "int", "bin": "bin", "oct": "oct", "bool": "bool",
         "ascii": "ascii", "ufix": "ufix", "sfix": "sfix", "enum": "enum"}
_FMT = re.compile(r"^(hex|udec|sdec|bin|oct|bool|ascii|ufix|sfix|enum)(\d+)?$")


class FmtError(ValueError):
    def text(self, tr=lambda t: t):
        return tr(self.args[0]).format(*self.args[1:])


def split(fmt, width=32):
    fmt = (fmt or "").strip().lower()
    if not fmt:
        return ("bool" if width == 1 else "hex"), 0
    m = _FMT.match(fmt)
    if not m:
        return "hex", 0
    return m.group(1), int(m.group(2) or 0)


def join(base, frac=0):
    return f"{base}{frac}" if base in ("ufix", "sfix") else base


def label(fmt, width=32):
    """Short name of a data type: hex, uint, int, bin, Q8.8 …"""
    base, frac = split(fmt, width)
    if base == "ufix":
        return f"Q{width - frac}.{frac}"
    if base == "sfix":
        return f"sQ{width - frac - 1}.{frac}"
    return SHORT[base]


def to_signed(value, width):
    value &= (1 << width) - 1
    return value - (1 << width) if width and value >> (width - 1) else value


def format_value(value, width, fmt="", meanings=None):
    """Text of an unsigned `width`-bit value in a data type; meanings: {value: name} for enum
    (the name alone, so the text can be typed back)."""
    width = max(1, width)
    value &= (1 << width) - 1
    base, frac = split(fmt, width)
    if base == "hex":
        return f"0x{value:0{(width + 3) // 4}X}"
    if base == "udec":
        return str(value)
    if base == "sdec":
        return str(to_signed(value, width))
    if base == "bin":
        digits = f"{value:0{width}b}"
        groups = [digits[max(0, i - 4):i] for i in range(len(digits), 0, -4)][::-1]
        return "0b" + "_".join(groups)
    if base == "oct":
        return f"0o{value:o}"
    if base == "bool":
        return "true" if value else "false"
    if base == "ascii":
        out = []
        for i in reversed(range((width + 7) // 8)):
            b = (value >> (8 * i)) & 0xFF
            out.append(chr(b) if 32 <= b < 127 and chr(b) not in "'\\" else f"\\x{b:02X}")
        return "'" + "".join(out) + "'"
    if base in ("ufix", "sfix"):
        raw = to_signed(value, width) if base == "sfix" else value
        return _fix_text(raw / (1 << frac), frac) if frac else str(raw)
    if base == "enum":
        text = (meanings or {}).get(value)
        return text if text else f"0x{value:0{(width + 3) // 4}X}"
    return f"0x{value:X}"


def _fix_text(x, frac=0):
    digits = max(6, math.ceil(frac * math.log10(2)) + 1) if frac else 6
    text = f"{x:.{digits}f}".rstrip("0")
    if text.endswith("."):
        text += "0"
    return "0.0" if text == "-0.0" else text


def parse_value(text, width, fmt="", meanings=None):
    """Inverse of format_value: an unsigned `width`-bit int. Prefixed numbers (0x 0b 0o) are
    always accepted; a plain number is read in the data type. Raises FmtError."""
    width = max(1, width)
    base, frac = split(fmt, width)
    raw = str(text).strip()
    if not raw:
        raise FmtError("Empty value")
    if meanings:
        low = raw.lower()
        for v, name in meanings.items():
            if name and low == name.strip().lower():
                return v
    if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in "'\"":
        body = raw[1:-1]
        if not body:
            raise FmtError("Empty value")
        data = body.encode("latin-1", "backslashreplace").decode("unicode_escape").encode("latin-1")
        v = 0
        for b in data:
            v = (v << 8) | b
        return _check(v, width)
    s = raw.replace("_", "").replace(" ", "")
    low = s.lower()
    if low in ("true", "false", "on", "off", "yes", "no", "evet", "hayır", "açık", "kapalı"):
        return 1 if low in ("true", "on", "yes", "evet", "açık") else 0
    signed = base in ("sdec", "sfix")
    if re.match(r"^-?0[xbo]", low):
        neg = low.startswith("-")
        try:
            v = int(low.lstrip("-"), 0)
        except ValueError:
            raise FmtError("'{0}' is not a number", text) from None
        return _check(-v if neg else v, width, signed=signed, allow_negative=signed)
    if base in ("ufix", "sfix"):
        try:
            x = float(s)
        except ValueError:
            raise FmtError("'{0}' is not a number", text) from None
        if not math.isfinite(x):
            raise FmtError("'{0}' is not a number", text)
        return _check(round(x * (1 << frac)), width, signed=signed, allow_negative=signed)
    radix = {"hex": 16, "bin": 2, "oct": 8}.get(base, 10)
    try:
        v = int(s, radix)
    except ValueError:
        raise FmtError("'{0}' cannot be read as {1}", text, label(fmt, width)) from None
    if base == "sdec":
        return _check(v, width, signed=True)
    if base in ("udec", "hex", "bin", "oct"):
        return _check(v, width, signed=False, allow_negative=False)
    if v < 0:
        return _check(v, width, signed=True)
    return _check(v, width)


def _check(v, width, signed=False, allow_negative=True):
    if v < 0 and not signed and not allow_negative:
        raise FmtError("{0} cannot be negative (unsigned {1}-bit range: 0..{2})", v, width, (1 << width) - 1)
    if v < 0 or signed:
        lo, hi = -(1 << (width - 1)), (1 << (width - 1)) - 1
        if not lo <= v <= hi:
            raise FmtError("{0} does not fit in the {1}-bit signed range ({2}..{3})", v, width, lo, hi)
        return v & ((1 << width) - 1)
    if v >> width:
        raise FmtError("{0} ({1:#x}) does not fit in {2} bits (at most {3})", v, v, width, (1 << width) - 1)
    return v


def is_literal(text):
    """Looks like a number of some data type (not a register or a name)."""
    t = str(text).strip()
    if not t:
        return False
    if t[0] in "'\"":
        return True
    s = t.replace("_", "").lower()
    if s in ("true", "false", "on", "off", "yes", "no", "evet", "hayır", "açık", "kapalı"):
        return True
    return bool(re.fullmatch(r"-?(0x[0-9a-f]+|0b[01]+|0o[0-7]+|\d+(\.\d*)?|\.\d+)", s))
