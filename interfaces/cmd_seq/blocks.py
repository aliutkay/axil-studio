"""Visual (block) programming for cmd_seq: the block catalogue, the workspace model, the project
blocks made from AXIL Studio's address map and the translation of a workspace into an assembler
program (seqasm syntax). No GUI here: blocks_ui.py draws and edits what this module holds.

A workspace is a list of scripts (a position and a stack of blocks). A script that starts with a
hat block ("when the program starts", "subroutine NAME") is part of the program; other scripts are
loose and ignored. C blocks (repeat, if, forever …) hold a stack in `body` (and `body2` for else).

Registers: R14 and R15 are the blocks' temporaries (read-modify-write of fields, constants that
must go through a register). Loop counters ("repeat", "every") use the counter register chosen in
the block, or with "auto" the highest register no block names, a different one for each nesting
depth (and for each script, so a subroutine does not clobber its caller's counters).
"""

import json
import re

import seq_core as S
import valfmt as V

FORMAT = "cmd_seq-blocks"
VERSION = 1
TMP_A, TMP_B = "R14", "R15"         # temporaries of the generated code
USER_REGS = [f"R{i}" for i in range(1, 14)]
AUTO = "auto"

# ---------------------------------------------------------------- categories
# (id, title, colour); colours as in block languages: one hue per category
CATEGORIES = [
    ("events", "Events", "#E6A800"),
    ("control", "Control", "#FFAB19"),
    ("project", "Project", "#0FBD8C"),
    ("bus", "Bus", "#4C97FF"),
    ("regs", "Registers", "#FF8C1A"),
    ("time", "Timing", "#5CB1D6"),
    ("seq", "Sequencer", "#9966FF"),
    ("subs", "Subroutines", "#FF6680"),
    ("more", "Advanced", "#7A869A"),
]
CAT_COLOR = {c: col for c, _, col in CATEGORIES}

# comparison operators of conditions; (label, op id)
CMP_OPS = [("=", "eq"), ("≠", "ne"), ("<", "lt"), ("≥", "ge"), (">", "gt"), ("≤", "le"),
           ("< (unsigned)", "lo"), ("≥ (unsigned)", "hs"), ("> (unsigned)", "hi"), ("≤ (unsigned)", "ls")]
CMP_LABEL = {k: v for v, k in CMP_OPS}
CMP_NOT = {"eq": "ne", "ne": "eq", "lt": "ge", "ge": "lt", "gt": "le", "le": "gt",
           "lo": "hs", "hs": "lo", "hi": "ls", "ls": "hi"}
EQ_OPS = [("=", "eq"), ("≠", "ne")]
ALU_OPS = [("+=", "ADD"), ("−=", "SUB"), ("&=", "AND"), ("|=", "OR"), ("^=", "XOR"), ("<<=", "SHL"), (">>=", "SHR")]
ALU_LABEL = {k: v for v, k in ALU_OPS}
EVENTS = [(str(i), str(i)) for i in range(8)]
# BR conditions (the "go to … if" block): (label, code)
FLAGS = [("always", "AL"), ("zero (=)", "Z"), ("not zero (≠)", "NZ"), ("less (<)", "LT"), ("greater or equal (≥)", "GE"),
         ("bus error", "ERR"), ("lower (< unsigned)", "LO"), ("higher or same (≥ unsigned)", "HS"),
         ("negative", "MI"), ("not negative", "PL")]
FLAG_LABEL = {k: v for v, k in FLAGS}


class Spec:
    """One kind of block. `rows`: the text of the header rows ({slot} = input); a C block has one
    row per mouth (+ the closing bar), so "if / else" has two. `shape`: stack, hat, cap (nothing
    may follow), c, c2 (two mouths), ccap (C block that never ends, e.g. forever)."""

    def __init__(self, kind, cat, shape, rows, slots=None, defaults=None, tip=""):
        self.kind, self.cat, self.shape = kind, cat, shape
        self.rows = [rows] if isinstance(rows, str) else list(rows)
        self.slots = dict(slots or {})
        self.defaults = dict(defaults or {})
        self.tip = tip

    @property
    def mouths(self):
        return {"c": 1, "ccap": 1, "c2": 2}.get(self.shape, 0)

    @property
    def is_cap(self):
        return self.shape in ("cap", "ccap")

    @property
    def is_hat(self):
        return self.shape == "hat"


# slot types: reg (R1..R13 menu), creg (auto / R1..R13), val (number, name or Rn), num (number or
# name), name (identifier), d (D-mem index: n, Rx, n+Rx), cmp / eq / alu / ev (menus),
# addr (project register), field (project bit field), fval (value of the field: menu + text), text
SPECS = {}


def _spec(*a, **k):
    s = Spec(*a, **k)
    SPECS[s.kind] = s


_spec("start", "events", "hat", "when the program starts", tip="The program starts here (ENTRY). END is added after the last block.")
_spec("const", "events", "stack", "constant {name} = {num}", {"name": "name", "num": "num"},
      {"name": "PERIOD", "num": "1000"}, "A name for a number (.equ); usable in every input")

_spec("repeat", "control", "c", ["repeat {n} times", ""], {"n": "val", "cnt": "creg"}, {"n": "10", "cnt": AUTO},
      "LOOP with a counter register (right-click: counter register)")
_spec("forever", "control", "ccap", ["forever", ""], tip="JMP back to the first block inside")
_spec("if", "control", "c", ["if {a} {op} {b} then", ""], {"a": "val", "op": "cmp", "b": "val"},
      {"a": "R1", "op": "eq", "b": "0"}, "CMP and a conditional branch")
_spec("ifelse", "control", "c2", ["if {a} {op} {b} then", "else", ""], {"a": "val", "op": "cmp", "b": "val"},
      {"a": "R1", "op": "eq", "b": "0"}, "CMP and a conditional branch")
_spec("while", "control", "c", ["while {a} {op} {b}", ""], {"a": "val", "op": "cmp", "b": "val"},
      {"a": "R1", "op": "lt", "b": "10"}, "The condition is checked before every pass")
_spec("until", "control", "c", ["repeat until {a} {op} {b}", ""], {"a": "val", "op": "cmp", "b": "val"},
      {"a": "R1", "op": "ge", "b": "10"}, "The condition is checked before every pass")
_spec("iferr", "control", "c", ["if a bus error happened", ""],
      tip="BR ERR: a bus access failed (with ERR_HALT = 0 the program goes on after a bus error)")
_spec("label", "control", "stack", "label {name}", {"name": "name"}, {"name": "here"})
_spec("goto", "control", "cap", "go to {name}", {"name": "name"}, {"name": "here"}, "JMP to a label block")
_spec("end", "control", "cap", "end program", tip="END: STATUS.DONE, IRQ_STAT.DONE")
_spec("kill", "control", "cap", "stop with error {code}", {"code": "num"}, {"code": "0x10"},
      "KILL: ERR_CODE = code (0x10..0xFF)")

_spec("p_write", "project", "stack", "write {addr} ← {val}", {"addr": "addr", "val": "val"}, {"val": "0"},
      "Write a register of an IP of the address map")
_spec("p_setf", "project", "stack", "set {field} to {fval}", {"field": "field", "fval": "fval"}, {"fval": "0"},
      "Read-modify-write: the other bits of the register keep their value (uses R14, R15)")
_spec("p_writef", "project", "stack", "write fields of {addr}", {"addr": "addr"}, {},
      "Writes every bit field of the register in one access; a field set to 'keep' keeps its value "
      "(the register is read first, uses R14, R15)")
_spec("p_read", "project", "stack", "read {addr} → {reg}", {"addr": "addr", "reg": "reg"}, {"reg": "R1"})
_spec("p_readd", "project", "stack", "read {addr} → D[{d}]", {"addr": "addr", "d": "d"}, {"d": "0"},
      "The value goes to D-mem, where the PC reads it")
_spec("p_getf", "project", "stack", "{reg} ← {field}", {"reg": "reg", "field": "field"}, {"reg": "R1"},
      "Read a bit field (shifted down to bit 0)")
_spec("p_waitf", "project", "stack", "wait until {field} {op} {fval}", {"field": "field", "op": "eq", "fval": "fval"},
      {"op": "eq", "fval": "1"}, "Polls the register (uses R14, R15)")
_spec("p_iff", "project", "c", ["if {field} {op} {fval} then", ""], {"field": "field", "op": "eq", "fval": "fval"},
      {"op": "eq", "fval": "1"}, "Reads the register once (uses R14, R15)")

_spec("wr", "bus", "stack", "write [{addr}] ← {val}", {"addr": "num", "val": "val"}, {"addr": "0x00000000", "val": "0"},
      "Bus write to an address (number or name, e.g. ADC_BASE+4)")
_spec("rd", "bus", "stack", "read [{addr}] → {reg}", {"addr": "num", "reg": "reg"}, {"addr": "0x00000000", "reg": "R1"})
_spec("rdd", "bus", "stack", "read [{addr}] → D[{d}]", {"addr": "num", "d": "d"}, {"addr": "0x00000000", "d": "0"})
_spec("wrr", "bus", "stack", "write [{base} + {off}] ← {val}", {"base": "reg", "off": "num", "val": "val"},
      {"base": "R8", "off": "0", "val": "0"}, "Address = register + offset")
_spec("rdr", "bus", "stack", "read [{base} + {off}] → {reg}", {"base": "reg", "off": "num", "reg": "reg"},
      {"base": "R8", "off": "0", "reg": "R1"}, "Address = register + offset")

_spec("set", "regs", "stack", "set {reg} to {val}", {"reg": "reg", "val": "val"}, {"reg": "R1", "val": "0"}, "LDI / MOV")
_spec("alu", "regs", "stack", "{reg} {op} {val}", {"reg": "reg", "op": "alu", "val": "val"},
      {"reg": "R1", "op": "ADD", "val": "1"}, "ADD SUB AND OR XOR SHL SHR")
_spec("ldd", "regs", "stack", "set {reg} to D[{d}]", {"reg": "reg", "d": "d"}, {"reg": "R1", "d": "0"}, "LDD")
_spec("std", "regs", "stack", "set D[{d}] to {val}", {"d": "d", "val": "val"}, {"d": "0", "val": "R1"}, "STD")

_spec("wait", "time", "stack", "wait {val} cycles", {"val": "val"}, {"val": "100"}, "WAIT")
_spec("every", "time", "ccap", ["every {n} cycles", ""], {"n": "val", "cnt": "creg"}, {"n": "PERIOD", "cnt": AUTO},
      "Exact period: TMR, then WAITT before every pass (does not drift with the bus latency)")
_spec("tmr", "time", "stack", "set {reg} to the timer", {"reg": "reg"}, {"reg": "R1"}, "TMR")
_spec("waitt", "time", "stack", "wait until timer ≥ {val}", {"val": "val"}, {"val": "R1"}, "WAITT (wrap-safe)")

_spec("snap", "seq", "stack", "publish D-mem (SNAP)", tip="Swaps the D-mem banks (CTRL.SNAP_EN = 1)")
_spec("sev", "seq", "stack", "send event {ev}", {"ev": "ev"}, {"ev": "0"}, "SEV: pulse on o_ev[n]")
_spec("wfe", "seq", "stack", "wait for event {ev}", {"ev": "ev"}, {"ev": "0"}, "WFE: wait for i_ev[n]")
_spec("irq", "seq", "stack", "interrupt (IRQ)", tip="IRQ_STAT.IRQ")
_spec("fence", "seq", "stack", "wait for the bus (FENCE)")
_spec("nop", "seq", "stack", "do nothing (NOP)")

_spec("sub", "subs", "hat", "subroutine {name}", {"name": "name"}, {"name": "my_sub"}, "CALL target; RET is added at the end")
_spec("call", "subs", "stack", "call {name}", {"name": "name"}, {"name": "my_sub"}, "CALL (4 levels)")
_spec("ret", "subs", "cap", "return", tip="RET")

_spec("cmp", "more", "stack", "compare {a} with {b}", {"a": "val", "b": "val"}, {"a": "R1", "b": "0"},
      "CMP: sets the flags for 'go to … if'")
_spec("brf", "more", "stack", "go to {name} if {flag}", {"name": "name", "flag": "flag"}, {"name": "here", "flag": "Z"},
      "BR: conditional jump to a label block, after 'compare' or an operation")
_spec("loopr", "more", "stack", "{reg} − 1, go to {name} if not 0", {"reg": "reg", "name": "name"},
      {"reg": "R4", "name": "here"}, "LOOP: the register minus 1; jumps to the label block while it is not 0")
_spec("asm", "more", "stack", "asm {text}", {"text": "text"}, {"text": "NOP"}, "One assembler line")
_spec("note", "more", "stack", "note {text}", {"text": "text"}, {"text": "…"}, "A comment in the program")

PALETTE_ORDER = list(SPECS)


# ---------------------------------------------------------------- model
_next_id = [1]


def new_id():
    _next_id[0] += 1
    return _next_id[0]


class Block:
    def __init__(self, kind, params=None, body=None, body2=None, bid=None):
        self.kind = kind
        self.spec = SPECS[kind]
        self.params = dict(self.spec.defaults)
        self.params.update(params or {})
        self.body = list(body or [])
        self.body2 = list(body2 or [])
        self.id = bid or new_id()

    def mouths(self):
        return [self.body, self.body2][:self.spec.mouths]

    def copy(self):
        return Block(self.kind, dict(self.params), [b.copy() for b in self.body], [b.copy() for b in self.body2])

    def to_dict(self):
        d = {"kind": self.kind}
        if self.params:
            d["params"] = dict(self.params)
        if self.body:
            d["body"] = [b.to_dict() for b in self.body]
        if self.body2:
            d["body2"] = [b.to_dict() for b in self.body2]
        return d

    @staticmethod
    def from_dict(d):
        if d.get("kind") not in SPECS:
            raise ValueError(f"unknown block '{d.get('kind')}'")
        return Block(d["kind"], d.get("params"), [Block.from_dict(b) for b in d.get("body", [])],
                     [Block.from_dict(b) for b in d.get("body2", [])])

    def walk(self):
        yield self
        for m in self.mouths():
            for b in m:
                yield from b.walk()

    def __repr__(self):
        return f"Block({self.kind}, {self.params})"


class Script:
    def __init__(self, x=0.0, y=0.0, blocks=None):
        self.x, self.y = float(x), float(y)
        self.blocks = list(blocks or [])

    @property
    def hat(self):
        return self.blocks[0] if self.blocks and self.blocks[0].spec.is_hat else None

    def to_dict(self):
        return {"x": round(self.x), "y": round(self.y), "blocks": [b.to_dict() for b in self.blocks]}


class Workspace:
    def __init__(self, scripts=None):
        self.scripts = list(scripts or [])

    def to_dict(self):
        return {"format": FORMAT, "version": VERSION, "scripts": [s.to_dict() for s in self.scripts if s.blocks]}

    def dumps(self):
        return json.dumps(self.to_dict(), indent=1, ensure_ascii=False)

    @staticmethod
    def from_dict(d):
        if d.get("format") != FORMAT:
            raise ValueError("not a cmd_seq block program")
        return Workspace([Script(s.get("x", 0), s.get("y", 0), [Block.from_dict(b) for b in s.get("blocks", [])])
                          for s in d.get("scripts", [])])

    @staticmethod
    def loads(text):
        return Workspace.from_dict(json.loads(text))

    def blocks(self):
        for s in self.scripts:
            for b in s.blocks:
                yield from b.walk()

    def find(self, bid):
        """(container list, index) of a block, or None."""
        def look(lst):
            for i, b in enumerate(lst):
                if b.id == bid:
                    return lst, i
                for m in b.mouths():
                    r = look(m)
                    if r:
                        return r
            return None
        for s in self.scripts:
            r = look(s.blocks)
            if r:
                return r
        return None

    def script_of(self, lst):
        return next((s for s in self.scripts if s.blocks is lst), None)

    # ---- editing (what the canvas does with a dragged stack) ------------------------------
    def detach(self, bid):
        """Take a block and everything below it out of its stack: returns that stack. A script
        left empty is removed."""
        where = self.find(bid)
        if not where:
            return []
        lst, i = where
        stack = lst[i:]
        del lst[i:]
        self.scripts = [s for s in self.scripts if s.blocks]
        return stack

    @staticmethod
    def can_insert(stack, lst, index, top_level=False):
        """A stack may go into `lst` at `index` when: it does not start with a hat (unless it
        becomes a new script); nothing would follow a cap block; nothing goes above a hat."""
        if not stack:
            return False
        if stack[0].spec.is_hat:
            return False
        if index > 0 and lst[index - 1].spec.is_cap:
            return False
        if index < len(lst) and stack[-1].spec.is_cap:
            return False
        if index == 0 and lst and lst[0].spec.is_hat:
            return False
        return True

    def insert(self, stack, lst, index):
        if not self.can_insert(stack, lst, index):
            return False
        lst[index:index] = stack
        return True

    def add_script(self, stack, x, y):
        s = Script(x, y, stack)
        self.scripts.append(s)
        return s

    def delete(self, bid):
        """Delete one block (the blocks below it move up; a C block's inner blocks go with it)."""
        where = self.find(bid)
        if not where:
            return
        lst, i = where
        del lst[i]
        self.scripts = [s for s in self.scripts if s.blocks]


KEEP = "keep"
OFF = "_off"                         # a disabled block: kept on the canvas, left out of the program


def kind_of(b, key):
    """The slot type of an input; the field inputs of "write fields of" ("f:NAME") are field values."""
    t = b.spec.slots.get(key)
    if t is None and key.startswith("f:"):
        return "fval"
    return t


def slot_keys(b):
    """The inputs of a block, the field inputs of "write fields of" included."""
    return list(b.spec.slots) + [k for k in b.params if k.startswith("f:") and not k.endswith(":fmt")]


def is_off(b):
    return bool(b.params.get(OFF))


def display(b, key):
    """The text an input of a block shows."""
    v = str(b.params.get(key, ""))
    t = kind_of(b, key)
    if t in ("cmp", "eq"):
        return CMP_LABEL.get(v, v)
    if t == "alu":
        return ALU_LABEL.get(v, v)
    if t == "flag":
        return FLAG_LABEL.get(v, v)
    return v


def block_text(b, tr=lambda t: t):
    """The first row of a block with its inputs filled in (comments, tooltips)."""
    return re.sub(r"\{(\w+)\}", lambda m: display(b, m.group(1)), tr(b.spec.rows[0])).strip()


# ---------------------------------------------------------------- the project's registers
def num(text):
    """int of a number literal (0x, 0b, decimal, _ separators), else None."""
    t = str(text).strip().replace("_", "")
    if re.fullmatch(r"-?(0x[0-9a-fA-F]+|0b[01]+|\d+)", t):
        return int(t, 0)
    return None


def is_reg(text):
    m = re.fullmatch(r"[Rr](\d+)", str(text).strip())
    return bool(m) and int(m.group(1)) <= 15


class Field:
    def __init__(self, d):
        self.name = d["name"]
        self.lsb = int(d["lsb"])
        self.width = int(d.get("width", 1))
        self.desc = d.get("desc", "")
        self.mask = ((1 << self.width) - 1) << self.lsb
        self.fmt = str(d.get("fmt", "") or "")  # data type of the register map ("" = auto)
        self.values = []                        # [(name, int)] from the value meanings
        for v in d.get("values", []):
            label = (v.get("write") or v.get("read") or "").strip()
            if label:
                self.values.append((label, int(str(v["value"]), 0)))
        self.meanings = {v: name for name, v in self.values}

    @property
    def default_fmt(self):
        """The data type its values are shown in: the register map's, else enum when the field
        has value meanings, else auto (bool for 1 bit, hex)."""
        if self.fmt:
            return self.fmt
        return "enum" if self.values else V.join(*V.split("", self.width))

    def value_of(self, text, fmt=None):
        """The int of a field value typed in a data type (default: the field's), or None."""
        try:
            return V.parse_value(text, self.width, fmt or self.default_fmt, self.meanings)
        except V.FmtError:
            return None


class Register:
    def __init__(self, inst, d, sym):
        self.inst = inst
        self.name = d["name"]
        self.offset = int(str(d["offset"]), 0)
        self.access = str(d.get("access", "RW")).upper()
        self.desc = d.get("desc", "")
        self.reset = int(str(d.get("reset", 0)), 0) & 0xFFFFFFFF
        self.addr = (inst.base + self.offset) & 0xFFFFFFFF
        self.sym = sym
        self.fields = [Field(f) for f in d.get("fields", [])]

    @property
    def key(self):
        return f"{self.inst.name}.{self.name}"

    def reset_text(self):
        """The reset value in the register's data type (default of the write blocks)."""
        w = self.whole
        return V.format_value(self.reset, 32, self.default_fmt, w.meanings if w else None)

    def field_reset_text(self, f):
        return V.format_value((self.reset >> f.lsb) & ((1 << f.width) - 1), f.width, f.default_fmt, f.meanings)

    @property
    def whole(self):
        """The field that is the whole register (32 bits at bit 0), if any."""
        return next((f for f in self.fields if f.lsb == 0 and f.width == 32), None)

    @property
    def default_fmt(self):
        f = self.whole
        return f.default_fmt if f else "hex"

    @property
    def writable(self):
        return "W" in self.access or self.access in ("PULSE",)

    @property
    def readable(self):
        return "R" in self.access

    def operand(self):
        return f"[{self.sym}]" if self.sym else f"[0x{self.addr:08X}]"


class Instance:
    def __init__(self, d):
        self.name = d["name"]
        self.kind = d.get("kind", "ip")
        self.ip = d.get("ip", "")
        self.base = int(d["base"])
        self.parent = d.get("parent", "")
        self.registers = []


class ProjectMap:
    """The IPs this sequencer reaches (the slaves under it in the address map), with their
    registers and bit fields, from AXIL Studio's address map (client.address_map())."""

    def __init__(self, entries=None, own=""):
        entries = list(entries or [])
        names = S.register_names(entries)
        by_name = {e["name"]: e for e in entries}

        def under(e):
            seen = set()
            p = e.get("parent", "")
            while p and p not in seen:
                if p == own:
                    return True
                seen.add(p)
                p = by_name.get(p, {}).get("parent", "")
            return False
        if own in by_name:
            reach = [e for e in entries if under(e)]
        else:                                   # not a project address map: every IP but the sequencers
            reach = [e for e in entries if e.get("kind") != "cmd_seq" and e["name"] != own]
        self.instances = []
        for e in reach:
            if e.get("kind") in ("cmd_seq", "subsystem"):
                continue
            inst = Instance(e)
            inst.registers = [Register(inst, r, names.get((e["name"], r["name"])))
                              for r in sorted(e.get("registers", []), key=S.offset_of)]
            self.instances.append(inst)
        self.externals = [i for i in self.instances if not i.registers]
        self.registers = {r.key: r for i in self.instances for r in i.registers}
        self.fields = {f"{r.key}.{f.name}": (r, f) for r in self.registers.values() for f in r.fields}

    def first(self, inst, what="addr", write=True):
        """Default selection of a project block for an instance."""
        regs = [r for r in inst.registers if (r.writable if write else r.readable)] or inst.registers
        if what == "addr":
            return regs[0].key if regs else ""
        for r in regs:
            if r.fields:
                return f"{r.key}.{r.fields[0].name}"
        return ""


# ---------------------------------------------------------------- data types of value inputs
M32 = 0xFFFFFFFF
NAME_EXPR = re.compile(r"[A-Za-z_]\w*(\s*[+\-]\s*\w+)*")


def is_typed(b, key):
    """Value inputs with a data type: values, field values and the value of a constant."""
    t = kind_of(b, key)
    return t in ("val", "fval") or (b.kind == "const" and key == "num")


def fmt_key(key):
    return f"{key}:fmt"


def field_of(b, key, pmap):
    """(register, field) a field value input belongs to, or None."""
    if pmap is None:
        return None
    if key.startswith("f:"):
        return pmap.fields.get(f"{b.params.get('addr', '')}.{key[2:]}")
    return pmap.fields.get(b.params.get("field", ""))


def writef_fields(r):
    """The bit fields "write fields of" shows for a register (not a field that is the whole register)."""
    return [f for f in r.fields if f is not r.whole] if r else []


def fill_fields(b, pmap, keep=False):
    """Inputs of "write fields of" for its register: the reset values (or keep); old ones removed."""
    for k in [k for k in b.params if k.startswith("f:")]:
        del b.params[k]
    r = pmap.registers.get(b.params.get("addr", "")) if pmap else None
    for f in writef_fields(r):
        b.params[f"f:{f.name}"] = KEEP if keep else r.field_reset_text(f)


def fields_word(b, pmap, names=()):
    """The word "write fields of" writes when every field is a number (None with keep, a register
    or a name)."""
    r = pmap.registers.get(b.params.get("addr", "")) if pmap else None
    fields = writef_fields(r)
    if not fields:
        return None
    word, every = 0, 0
    for f in fields:
        n, _e = literal_value(b, f"f:{f.name}", pmap, names)
        if n is None:
            return None
        word |= (n << f.lsb) & f.mask
        every |= f.mask
    return word | (r.reset & ~every & M32)


def split_fields(b, pmap):
    """"write fields of" as one "set FIELD to" block per field that is not kept."""
    out = []
    for k in slot_keys(b):
        if k.startswith("f:") and str(b.params.get(k, "")).strip() not in ("", KEEP):
            p = {"field": f"{b.params.get('addr', '')}.{k[2:]}", "fval": b.params[k]}
            if b.params.get(fmt_key(k)):
                p[fmt_key("fval")] = b.params[fmt_key(k)]
            out.append(Block("p_setf", p))
    return out


def value_menu(b, key, pmap):
    """A field value chosen from a menu (bool, value meanings) instead of typed."""
    if kind_of(b, key) != "fval":
        return False
    rf = field_of(b, key, pmap)
    if not rf:
        return False
    fmt = V.split(slot_type(b, key, pmap)[0] or "", rf[1].width)[0]
    return bool(rf[1].values) or fmt in ("bool", "enum")


def slot_type(b, key, pmap=None):
    """(data type, width, meanings, default type) of a value input. The type is the one chosen
    in the block, else the register map's (field values; a register written whole), else None:
    any number notation."""
    explicit = b.params.get(fmt_key(key)) or None
    if kind_of(b, key) == "fval" and pmap is not None:
        rf = field_of(b, key, pmap)
        if rf:
            f = rf[1]
            return explicit or f.default_fmt, f.width, f.meanings, f.default_fmt
    if b.kind == "p_write" and key == "val" and pmap is not None:
        r = pmap.registers.get(b.params.get("addr", ""))
        if r:
            w = r.whole
            return explicit or r.default_fmt, 32, (w.meanings if w else None), r.default_fmt
    return explicit, 32, None, None


def parse_auto(text):
    """A number in any notation (decimal, 0x, 0b, 0o; negative): unsigned 32-bit, else None."""
    s = str(text).strip().replace("_", "").lower()
    m = re.fullmatch(r"(-?)(0x[0-9a-f]+|0b[01]+|0o[0-7]+|\d+)", s)
    if not m:
        return None
    v = int(m.group(2), 0) * (-1 if m.group(1) else 1)
    if not -(1 << 31) <= v <= M32:
        return None
    return v & M32


def literal_value(b, key, pmap=None, names=()):
    """(value, error) of a value input: (int, None) for a number in the input's data type,
    (None, None) for a register or a name, (None, FmtError) for a number that does not fit."""
    v = str(b.params.get(key, "")).strip()
    if not v or is_reg(v) or v in names or (v == KEEP and key.startswith("f:")):
        return None, None
    fmt, width, meanings, _ = slot_type(b, key, pmap)
    if meanings:
        low = v.lower()
        for n, name in meanings.items():
            if name.strip().lower() == low:
                return n, None
    if fmt is None:
        n = parse_auto(v)
        if n is not None:
            return n, None
        if not V.is_literal(v):
            return None, None
        fmt = "udec"
    try:
        return V.parse_value(v, width, fmt, meanings), None
    except V.FmtError as exc:
        if V.is_literal(v) or not NAME_EXPR.fullmatch(v):
            return None, exc
        return None, None                       # a name of the assembler (address map, .equ)


def set_type(b, key, fmt, pmap=None, names=()):
    """Choose the data type of a value input (None: back to the default); a number is
    rewritten in the new type."""
    n, _err = literal_value(b, key, pmap, names)
    if fmt:
        b.params[fmt_key(key)] = fmt
    else:
        b.params.pop(fmt_key(key), None)
    if n is not None:
        new, width, meanings, _ = slot_type(b, key, pmap)
        b.params[key] = V.format_value(n, width, new, meanings) if new else str(n)


def type_label(b, key, pmap=None):
    """Short name of the data type an input shows ("" when it takes any notation)."""
    fmt, width, _m, _d = slot_type(b, key, pmap)
    return V.label(fmt, width) if fmt else ""


# ---------------------------------------------------------------- code generation
class GenError(Exception):
    pass


class Program:
    """Result of generate(): the assembler text, the block of every line (1-based) and the errors."""

    def __init__(self):
        self.lines = []             # (text, block id or None)
        self.errors = []            # (block id or None, message template, format arguments)

    @property
    def text(self):
        return "\n".join(t for t, _ in self.lines) + "\n"

    def messages(self, tr=lambda t: t):
        """[(block id, text)] of the errors, translated with `tr`."""
        return [(bid, tr(msg).format(*args)) for bid, msg, args in self.errors]

    def block_of_line(self, no):
        if 1 <= no <= len(self.lines):
            return self.lines[no - 1][1]
        return None


class _Gen:
    def __init__(self, ws, pmap, syms=None):
        self.ws, self.pmap = ws, pmap or ProjectMap()
        self.syms = dict(syms or {})
        self.out = Program()
        self.n_label = 0
        self.user_regs = self._used_registers()
        self.free = [r for r in reversed(USER_REGS) if r not in self.user_regs]
        self.depth_base = 0
        blocks = list(ws.blocks())
        self.consts = {}
        for b in blocks:
            if b.kind == "const":
                n, _e = literal_value(b, "num", self.pmap, self.syms)
                if n is None:
                    n = self.syms.get(str(b.params.get("num", "")).strip())
                self.consts[str(b.params.get("name", "")).strip()] = n
        self.names = set(self.syms) | set(self.consts)
        self.taken = self.names | {str(b.params.get("name", "")).strip() for b in blocks if b.kind in ("label", "sub")}

    # ---- helpers
    def _used_registers(self):
        used = set()
        for b in self.ws.blocks():
            for k in slot_keys(b):
                t = kind_of(b, k)
                v = str(b.params.get(k, ""))
                if t == "creg" and v == AUTO:
                    continue
                for m in re.finditer(r"\b[Rr](\d+)\b", v):
                    used.add(f"R{int(m.group(1))}")
        return used

    def label(self, hint="L"):
        while True:
            self.n_label += 1
            name = f"_{hint}{self.n_label}"
            if name not in self.taken:
                return name

    def known(self, text):
        """The int of a number or a name (.equ constant, address map), else None."""
        t = str(text).strip()
        n = parse_auto(t)
        if n is not None:
            return n
        if t in self.consts:
            return self.consts[t]
        return self.syms.get(t)

    def emit(self, text, b=None, indent=True):
        self.out.lines.append((("        " if indent else "") + text, b.id if b is not None else None))

    def put_label(self, name, b=None):
        self.out.lines.append((f"{name}:", b.id if b is not None else None))

    def err(self, b, msg, *args):
        raise GenError((b.id if b is not None else None, msg, args))

    def p(self, b, key):
        v = str(b.params.get(key, "")).strip()
        if not v:
            self.err(b, "'{0}' is empty", key)
        return v

    def reg(self, b, key):
        v = self.p(b, key).upper()
        if not is_reg(v):
            self.err(b, "register expected (R1..R13), got '{0}'", v)
        return v

    def value(self, b, key):
        """A value operand: Rn, a number (in the input's data type) or a name (expression)."""
        v = self.p(b, key)
        if is_reg(v):
            return v.upper()
        if is_typed(b, key):
            n, e = literal_value(b, key, self.pmap, self.names)
            if e is not None:
                self.err(b, e.args[0], *e.args[1:])
            if n is not None:
                if re.fullmatch(r"\d+", v) and int(v) == n:
                    return v                     # a plain decimal stays as it was typed
                return f"0x{n:X}" if n > 9 else str(n)
        if not re.fullmatch(r"[\w\s+\-]+", v):
            self.err(b, "not a number, name or register: '{0}'", v)
        return v

    def to_reg(self, b, key, tmp):
        """A value in a register (WR, CMP need one): Rn as it is, else LDI tmp."""
        v = self.value(b, key)
        if is_reg(v):
            return v
        self.emit(f"LDI   {tmp}, {v}", b)
        return tmp

    def dref(self, b, key):
        v = self.p(b, key).replace(" ", "")
        if not re.fullmatch(r"[\w+\-]+", v) or v.startswith(("+", "-")) or v.endswith(("+", "-")):
            self.err(b, "D-mem index expected (n, Rx or n+Rx), got '{0}'", v)
        return f"D[{v.upper() if is_reg(v) else v}]"

    def name(self, b, key):
        v = self.p(b, key)
        if not re.fullmatch(r"[A-Za-z_]\w*", v) or is_reg(v):
            self.err(b, "name expected (letters, digits, _), got '{0}'", v)
        return v

    def register(self, b, key="addr"):
        k = self.p(b, key)
        r = self.pmap.registers.get(k)
        if r is None:
            self.err(b, "{0} is not in the address map under this sequencer", k)
        return r

    def field(self, b, key="field"):
        k = self.p(b, key)
        rf = self.pmap.fields.get(k)
        if rf is None:
            self.err(b, "{0} is not a bit field in the address map under this sequencer", k)
        return rf

    def counter(self, b, depth):
        v = str(b.params.get("cnt", AUTO)).strip()
        if v and v != AUTO:
            if not is_reg(v):
                self.err(b, "counter register expected, got '{0}'", v)
            return v.upper()
        i = self.depth_base + depth
        if i >= len(self.free):
            self.err(b, "no free register for the loop counter: choose one (right-click → counter register)")
        return self.free[i]

    def branch(self, op, target, b):
        """Branch to target when `CMP a, b` gave `a op b`."""
        simple = {"eq": "Z", "ne": "NZ", "lt": "LT", "ge": "GE", "lo": "LO", "hs": "HS"}
        if op in simple:
            self.emit(f"BR    {simple[op]}, {target}", b)
        elif op in ("le", "ls"):
            self.emit(f"BR    Z, {target}", b)
            self.emit(f"BR    {'LT' if op == 'le' else 'LO'}, {target}", b)
        elif op in ("gt", "hi"):
            skip = self.label("n")
            self.emit(f"BR    Z, {skip}", b)
            self.emit(f"BR    {'GE' if op == 'gt' else 'HS'}, {target}", b)
            self.put_label(skip, b)
        else:
            self.err(b, "unknown comparison '{0}'", op)

    def compare(self, b):
        a = self.to_reg(b, "a", TMP_A)
        rhs = self.value(b, "b")
        self.emit(f"CMP   {a}, {rhs}", b)
        op = str(b.params.get("op", "eq"))
        if op not in CMP_NOT:
            self.err(b, "unknown comparison '{0}'", op)
        return op

    def field_value(self, b, f, key="fval"):
        """The int of the field value input (in its data type), or None for a register / name."""
        self.p(b, key)
        n, e = literal_value(b, key, self.pmap, self.names)
        if e is not None:
            self.err(b, e.args[0], *e.args[1:])
        return n

    def field_test(self, b):
        """R15 = register & mask, compared with the value in place: returns the comparison."""
        r, f = self.field(b)
        self.emit(f"RD    {TMP_B}, {r.operand()}", b)
        self.emit(f"AND   {TMP_B}, 0x{f.mask:08X}", b)
        v = self.field_value(b, f)
        if v is not None:
            self.emit(f"CMP   {TMP_B}, 0x{(v << f.lsb) & 0xFFFFFFFF:08X}", b)
        else:
            src = self.value(b, "fval")
            self.emit(f"{'MOV' if is_reg(src) else 'LDI'}   {TMP_A}, {src}", b)
            if f.lsb:
                self.emit(f"SHL   {TMP_A}, {f.lsb}", b)
            self.emit(f"CMP   {TMP_B}, {TMP_A}", b)
        op = str(b.params.get("op", "eq"))
        if op not in ("eq", "ne"):
            self.err(b, "unknown comparison '{0}'", op)
        return op

    # ---- blocks
    def stack(self, blocks, depth):
        for b in blocks:
            if is_off(b):
                self.emit(f"; (disabled) {self.summary(b)}", b)
                continue
            try:
                self.block(b, depth)
            except GenError as exc:
                self.out.errors.append(exc.args[0])

    def summary(self, b):
        return block_text(b)

    def block(self, b, depth):
        k = b.kind
        if k not in ("note", "asm", "label", "const"):
            self.emit(f"; {self.summary(b)}", b)
        if k in ("start", "sub", "const"):
            return                                  # handled by the script / header
        if k == "repeat":
            cnt = self.counter(b, depth)
            n = self.value(b, "n")
            end, top = self.label("end"), self.label("rep")
            nv = None if is_reg(n) else self.known(n)
            if nv is not None and nv <= 0:
                self.emit("; repeat 0 times: skipped", b)
                return
            self.emit(f"{'MOV' if is_reg(n) else 'LDI'}   {cnt}, {n}", b)
            if nv is None:                          # a register or a name might be 0
                self.emit(f"CMP   {cnt}, 0", b)
                self.emit(f"BR    Z, {end}", b)
            self.put_label(top, b)
            self.stack(b.body, depth + 1)
            self.emit(f"LOOP  {cnt}, {top}", b)
            self.put_label(end, b)
        elif k == "forever":
            top = self.label("loop")
            self.put_label(top, b)
            self.stack(b.body, depth)
            self.emit(f"JMP   {top}", b)
        elif k in ("if", "ifelse"):
            op = self.compare(b)
            other, end = self.label("else"), self.label("fi")
            self.branch(CMP_NOT[op], other if k == "ifelse" else end, b)
            self.stack(b.body, depth)
            if k == "ifelse":
                self.emit(f"JMP   {end}", b)
                self.put_label(other, b)
                self.stack(b.body2, depth)
            self.put_label(end, b)
        elif k in ("while", "until"):
            top, end = self.label("while"), self.label("wend")
            self.put_label(top, b)
            op = self.compare(b)
            self.branch(CMP_NOT[op] if k == "while" else op, end, b)
            self.stack(b.body, depth)
            self.emit(f"JMP   {top}", b)
            self.put_label(end, b)
        elif k == "iferr":
            then, end = self.label("err"), self.label("fi")
            self.emit(f"BR    ERR, {then}", b)
            self.emit(f"JMP   {end}", b)
            self.put_label(then, b)
            self.stack(b.body, depth)
            self.put_label(end, b)
        elif k == "label":
            self.put_label(self.name(b, "name"), b)
        elif k == "goto":
            self.emit(f"JMP   {self.name(b, 'name')}", b)
        elif k == "end":
            self.emit("END", b)
        elif k == "kill":
            code = self.p(b, "code")
            v = num(code)
            if v is not None and not 0x10 <= v <= 0xFF:
                self.err(b, "error code must be 0x10..0xFF")
            self.emit(f"KILL  {code}", b)
        elif k == "p_write":
            r = self.register(b)
            src = self.to_reg(b, "val", TMP_B)
            self.emit(f"WR    {r.operand()}, {src}", b)
        elif k == "p_setf":
            r, f = self.field(b)
            v = self.field_value(b, f)
            self.emit(f"RD    {TMP_A}, {r.operand()}", b)
            if f.width < 32:
                self.emit(f"AND   {TMP_A}, 0x{~f.mask & 0xFFFFFFFF:08X}", b)
            if v is not None:
                if f.width < 32:
                    if v:
                        self.emit(f"OR    {TMP_A}, 0x{(v << f.lsb) & 0xFFFFFFFF:08X}", b)
                else:
                    self.emit(f"LDI   {TMP_A}, 0x{v:08X}", b)
            else:
                src = self.value(b, "fval")
                self.emit(f"{'MOV' if is_reg(src) else 'LDI'}   {TMP_B}, {src}", b)
                if f.lsb:
                    self.emit(f"SHL   {TMP_B}, {f.lsb}", b)
                if f.width < 32:
                    self.emit(f"AND   {TMP_B}, 0x{f.mask:08X}", b)
                    self.emit(f"OR    {TMP_A}, {TMP_B}", b)
                else:
                    self.emit(f"MOV   {TMP_A}, {TMP_B}", b)
            self.emit(f"WR    {r.operand()}, {TMP_A}", b)
        elif k == "p_writef":
            self.write_fields(b)
        elif k == "p_read":
            r = self.register(b)
            self.emit(f"RD    {self.reg(b, 'reg')}, {r.operand()}", b)
        elif k == "p_readd":
            r = self.register(b)
            self.emit(f"RD    {self.dref(b, 'd')}, {r.operand()}", b)
        elif k == "p_getf":
            r, f = self.field(b)
            dst = self.reg(b, "reg")
            self.emit(f"RD    {dst}, {r.operand()}", b)
            if f.lsb:
                self.emit(f"SHR   {dst}, {f.lsb}", b)
            if f.width < 32:
                self.emit(f"AND   {dst}, 0x{(1 << f.width) - 1:X}", b)
        elif k == "p_waitf":
            top = self.label("poll")
            self.put_label(top, b)
            op = self.field_test(b)
            self.branch(CMP_NOT[op], top, b)
        elif k == "p_iff":
            end = self.label("fi")
            op = self.field_test(b)
            self.branch(CMP_NOT[op], end, b)
            self.stack(b.body, depth)
            self.put_label(end, b)
        elif k in ("wr", "wrr"):
            addr = (f"{self.reg(b, 'base')}+{self.value(b, 'off')}" if k == "wrr" else self.value(b, "addr"))
            src = self.to_reg(b, "val", TMP_B)
            self.emit(f"WR    [{addr}], {src}", b)
        elif k in ("rd", "rdr"):
            addr = (f"{self.reg(b, 'base')}+{self.value(b, 'off')}" if k == "rdr" else self.value(b, "addr"))
            self.emit(f"RD    {self.reg(b, 'reg')}, [{addr}]", b)
        elif k == "rdd":
            self.emit(f"RD    {self.dref(b, 'd')}, [{self.value(b, 'addr')}]", b)
        elif k == "set":
            v = self.value(b, "val")
            self.emit(f"{'MOV' if is_reg(v) else 'LDI'}   {self.reg(b, 'reg')}, {v}", b)
        elif k == "alu":
            op = str(b.params.get("op", "ADD"))
            if op not in ALU_LABEL:
                self.err(b, "unknown operation '{0}'", op)
            self.emit(f"{op:<5} {self.reg(b, 'reg')}, {self.value(b, 'val')}", b)
        elif k == "ldd":
            self.emit(f"LDD   {self.reg(b, 'reg')}, {self.dref(b, 'd')}", b)
        elif k == "std":
            src = self.to_reg(b, "val", TMP_B)
            self.emit(f"STD   {self.dref(b, 'd')}, {src}", b)
        elif k == "wait":
            self.emit(f"WAIT  {self.value(b, 'val')}", b)
        elif k == "waitt":
            self.emit(f"WAITT {self.value(b, 'val')}", b)
        elif k == "tmr":
            self.emit(f"TMR   {self.reg(b, 'reg')}", b)
        elif k == "every":
            t = self.counter(b, depth)
            n = self.value(b, "n")
            top = self.label("tick")
            self.emit(f"TMR   {t}", b)
            self.put_label(top, b)
            self.emit(f"ADD   {t}, {n}", b)
            self.emit(f"WAITT {t}", b)
            self.stack(b.body, depth + 1)
            self.emit(f"JMP   {top}", b)
        elif k in ("snap", "irq", "fence", "nop"):
            self.emit(k.upper(), b)
        elif k in ("sev", "wfe"):
            ev = self.p(b, "ev")
            if num(ev) is None or not 0 <= num(ev) <= 7:
                self.err(b, "event number must be 0..7")
            self.emit(f"{k.upper():<5} {ev}", b)
        elif k == "call":
            name = self.name(b, "name")
            if name not in self.subs:
                self.err(b, "no subroutine '{0}'", name)
            self.emit(f"CALL  {name}", b)
        elif k == "ret":
            self.emit("RET", b)
        elif k == "cmp":
            a = self.to_reg(b, "a", TMP_A)
            self.emit(f"CMP   {a}, {self.value(b, 'b')}", b)
        elif k == "brf":
            flag = str(b.params.get("flag", "AL"))
            if flag not in FLAG_LABEL:
                self.err(b, "unknown condition '{0}'", flag)
            self.emit(f"BR    {flag}, {self.name(b, 'name')}", b)
        elif k == "loopr":
            self.emit(f"LOOP  {self.reg(b, 'reg')}, {self.name(b, 'name')}", b)
        elif k == "asm":
            text = str(b.params.get("text", "")).strip()
            if text:
                self.emit(text, b)
        elif k == "note":
            self.emit(f"; {b.params.get('text', '')}", b)
        else:
            self.err(b, "unknown block '{0}'", k)

    def write_fields(self, b):
        """One write of every field: constants are merged; a field set to keep (or one the block
        does not list) keeps its value, so then the register is read first."""
        r = self.register(b)
        fields = writef_fields(r)
        if not fields:
            self.err(b, "{0} has no bit fields", r.key)
        const, mask, dyn = 0, 0, []
        for f in fields:
            key = f"f:{f.name}"
            text = str(b.params.get(key, KEEP)).strip()
            if text == KEEP or not text:
                continue
            v = self.field_value(b, f, key)
            mask |= f.mask
            if v is None:
                dyn.append((f, self.value(b, key)))
            else:
                const |= (v << f.lsb) & f.mask
        if not mask:
            self.err(b, "every field is set to keep: nothing to write")
        every = 0
        for f in fields:
            every |= f.mask
        if mask == every:                       # nothing kept: no read; other bits at their reset value
            self.emit(f"LDI   {TMP_A}, 0x{const | (r.reset & ~every & M32):08X}", b)
        else:
            self.emit(f"RD    {TMP_A}, {r.operand()}", b)
            self.emit(f"AND   {TMP_A}, 0x{~mask & M32:08X}", b)
            if const:
                self.emit(f"OR    {TMP_A}, 0x{const:08X}", b)
        for f, src in dyn:
            self.emit(f"{'MOV' if is_reg(src) else 'LDI'}   {TMP_B}, {src}", b)
            if f.lsb:
                self.emit(f"SHL   {TMP_B}, {f.lsb}", b)
            self.emit(f"AND   {TMP_B}, 0x{f.mask:08X}", b)
            self.emit(f"OR    {TMP_A}, {TMP_B}", b)
        self.emit(f"WR    {r.operand()}, {TMP_A}", b)

    @staticmethod
    def max_depth(blocks, d=0):
        m = d
        for b in blocks:
            nd = d + 1 if b.kind in ("repeat", "every") and str(b.params.get("cnt", AUTO)) == AUTO else d
            m = max(m, nd)
            for body in b.mouths():
                m = max(m, _Gen.max_depth(body, nd))
        return m

    def run(self):
        scripts = [s for s in self.ws.scripts if s.hat is not None]
        mains = [s for s in scripts if s.hat.kind == "start"]
        subs = [s for s in scripts if s.hat.kind == "sub"]
        self.subs = {}
        for s in subs:
            n = str(s.hat.params.get("name", "")).strip()
            if n in self.subs:
                self.out.errors.append((s.hat.id, "subroutine '{0}' defined twice", (n,)))
            self.subs[n] = s
        self.emit("; generated by the cmd_seq block editor", indent=False)
        self.emit(f"; temporaries: {TMP_A}, {TMP_B}", indent=False)
        consts = [b for s in scripts for blk in s.blocks for b in blk.walk() if b.kind == "const"]
        for b in consts:
            try:
                v = self.value(b, "num")
                if is_reg(v):
                    self.err(b, "not a number, name or register: '{0}'", v)
                self.emit(f".equ {self.name(b, 'name')} {v}", b, indent=False)
            except GenError as exc:
                self.out.errors.append(exc.args[0])
        if not mains:
            self.out.errors.append((None, "no 'when the program starts' block", ()))
        for s in mains[1:]:
            self.out.errors.append((s.hat.id, "only one 'when the program starts' block", ()))
        for s in mains[:1] + subs:
            hat = s.hat
            self.out.lines.append(("", None))
            if hat.kind == "sub":
                try:
                    self.put_label(self.name(hat, "name"), hat)
                except GenError as exc:
                    self.out.errors.append(exc.args[0])
            else:
                self.emit("; ---- main", hat, indent=False)
            body = s.blocks[1:]
            self.stack(body, 0)
            self.depth_base += self.max_depth(body)
            last = next((b for b in reversed(body) if b.kind != "note"), None)
            if last is None or not last.spec.is_cap:
                self.emit("END" if hat.kind == "start" else "RET", hat)
        return self.out


def generate(ws, pmap=None, syms=None):
    """Workspace -> Program (assembler text, line -> block, errors). syms: the assembler's
    names of the address map (they are not read as numbers of a data type)."""
    return _Gen(ws, pmap, syms).run()


# ---------------------------------------------------------------- palette
MODES = {"all": None, "write": ("p_write", "p_writef", "p_setf"), "read": ("p_read", "p_readd", "p_getf"),
         "fields": ("p_setf", "p_getf", "p_waitf", "p_iff")}
MODE_TITLES = [("all", "All"), ("write", "Write"), ("read", "Read"), ("fields", "Fields")]


def project_blocks(pmap, inst_name=None, reg=None, mode="all"):
    """The palette of one IP under the sequencer (default: the first with registers): for each
    register its write / read blocks, for each bit field its set / read / wait / if blocks; the
    values preset to the reset values in the register map's data types. `reg`: only that
    register; `mode`: all, write, read or fields (MODES).
    Items: Block, ("header", text) or ("sub", text, tooltip, register name, offset, access)."""
    insts = [i for i in (pmap.instances if pmap else []) if i.registers]
    inst = next((i for i in insts if i.name == inst_name), insts[0] if insts else None)
    if inst is None:
        return [("header", "No IP with registers under this sequencer in the address map")]
    kinds = MODES.get(mode)
    items = []
    for r in inst.registers:
        if reg and r.name != reg:
            continue
        group = []
        if r.writable:
            group.append(Block("p_write", {"addr": r.key, "val": r.reset_text()}))
            if len(writef_fields(r)) > 1:
                wf = Block("p_writef", {"addr": r.key})
                fill_fields(wf, pmap)
                group.append(wf)
        if r.readable:
            group.append(Block("p_read", {"addr": r.key}))
            group.append(Block("p_readd", {"addr": r.key}))
        for f in r.fields:
            if f is r.whole:
                continue
            key = f"{r.key}.{f.name}"
            if r.writable:
                group.append(Block("p_setf", {"field": key, "fval": r.field_reset_text(f)}))
            if r.readable:
                one = V.format_value(1, f.width, f.default_fmt, f.meanings)
                group.append(Block("p_getf", {"field": key}))
                group.append(Block("p_waitf", {"field": key, "fval": one}))
                group.append(Block("p_iff", {"field": key, "fval": one}))
        group = [b for b in group if kinds is None or b.kind in kinds]
        if group:
            items.append(("sub", f"{r.name}   +0x{r.offset:02X}   {r.access}", r.desc, r.name,
                          f"+0x{r.offset:02X}", r.access))
            items += group
    return items


def category_blocks(cat, pmap, inst_name=None, reg=None, mode="all"):
    """The palette items of one category (project: the blocks of one IP, project_blocks)."""
    if cat == "project":
        return project_blocks(pmap, inst_name, reg, mode)
    return [Block(k) for k in PALETTE_ORDER if SPECS[k].cat == cat and not k.startswith("p_")]


def palette(pmap, inst_name=None, reg=None, mode="all"):
    """[(category, [Block | header])]: the blocks of the palette; the project category holds
    the blocks of one IP (project_blocks)."""
    return [(cat, category_blocks(cat, pmap, inst_name, reg, mode)) for cat, _title, _col in CATEGORIES]


def starter_workspace():
    """A new workspace: the start hat with a small example."""
    return Workspace([Script(40, 40, [Block("start"), Block("set", {"reg": "R1", "val": "0"}),
                                      Block("repeat", {"n": "10"}, [Block("alu", {"reg": "R1", "op": "ADD", "val": "1"}),
                                                                    Block("std", {"d": "0", "val": "R1"})]),
                                      Block("end")])])
