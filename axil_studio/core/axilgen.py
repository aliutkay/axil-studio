"""
axilgen.py - AXI4-Lite register wrapper generator based on ZipCPU easyaxil.v

A register specification (registers made of typed bit fields) is turned into:
  <module>.v          AXI4-Lite slave: ZipCPU wb2axip easyaxil.v (hdl/easyaxil.v) with this IP's
                      registers in its "AXI-lite register logic" section and IP-side ports
  <module>_pk.v       optional HDL Designer block around it (SLAVE_AXI_REQ/RSP packed ports)
  <module>_tb.v       self-checking Icarus Verilog testbench
  <module>_inst.v     Verilog instantiation template (and <module>_pk_inst.v)
  <module>_regs.md    register map documentation
  <module>.hdlspec.json the HDL spec: the only input of the Verilog files (hdlspec.py)
  <module>.regspec.json the full register map (descriptions, value meanings ...; open it again)
  <module>_regmap.xlsx  register map workbook (when openpyxl is installed)

The Verilog files are made from the HDL spec alone (hdlspec.py): the register map reduced to the
data that changes the code. The document and workbook also use descriptions and the
IP's address (`base`). No project or address map is read here.

Field kinds
  RW     control bits written by the bus, driven to the IP     -> output o_<reg>_<field>
  RO     status bits read from the IP (optional 2-FF sync)      -> input  i_<reg>_<field>
  PULSE  write 1 to emit a one-clock pulse, reads 0             -> output o_<reg>_<field>
  W1C    sticky event flags set by the IP, write 1 to clear     -> input  i_<reg>_<field> (set)
         optionally ORed into o_irq
  CONST  read-only constant (ID, version)                       -> no port
Register options
  wr_strobe  one-clock o_<reg>_wr after each write to the register
  rd_strobe  one-clock o_<reg>_rd after each read (e.g. FIFO pop)

Only address bits [REG_AW+1:2] are decoded, so the full interconnect address can be connected.
"""

import json
import os
import random
import re
from dataclasses import dataclass, field
from typing import List, Optional

from .model import EnumValue, single_line, write_json
from axil_studio.i18n import tr

SPEC_FORMAT = "axil-regspec"
KINDS = ("RW", "RO", "PULSE", "W1C", "CONST", "W1S", "W1T", "W0C", "RC", "RS")
KIND_HELP = {
    "RW": tr("Control: written by the bus, output to the IP (o_)"),
    "RO": tr("Status: input from the IP (i_), read by the bus"),
    "PULSE": tr("Writing 1 gives a one-clock pulse (o_), reads 0"),
    "W1C": tr("IP event flag (i_ sets it), held, cleared by writing 1"),
    "CONST": tr("Constant value (ID, version), no port"),
    "W1S": tr("Control (o_): writing 1 sets a bit, 0 leaves it (SystemRDL woset)"),
    "W1T": tr("Control (o_): writing 1 inverts a bit, 0 leaves it (SystemRDL wot)"),
    "W0C": tr("IP event flag (i_ sets it), held, cleared by writing 0 (SystemRDL stickybit, wzc)"),
    "RC": tr("IP event flag (i_ sets it), held, cleared by reading it (SystemRDL stickybit, rclr)"),
    "RS": tr("Control (o_): written by the bus, set to all ones by reading it (SystemRDL rset)"),
}
# Kinds the register map editor offers (owner-approved screens 2026-12-17: all of them)
EDITOR_KINDS = ("RW", "RO", "PULSE", "W1C", "W1S", "W1T", "W0C", "RC", "RS", "CONST")
LEGEND_KINDS = ("RW", "RO", "PULSE", "W1C", "CONST")     # one per colour
# Kinds with a register in the slave that the bus writes and the IP reads (o_), besides RW
STORED_KINDS = ("W1S", "W1T", "RS")
# IP event flags (i_ sets them, held until the bus clears them), besides W1C
STICKY_KINDS = ("W0C", "RC")
SW_WRITE_KINDS = ("RW", "PULSE", "W1C", "W1S", "W1T", "W0C", "RS")    # a bus write changes them (not RO, CONST, RC)
# SystemRDL field properties of step 3.3b batch B and the kinds they apply to
HW_WRITE_KINDS = ("RW",) + STORED_KINDS                 # hwset / hwclr / we: the IP also writes the field
FLAG_KINDS = ("W1C",) + STICKY_KINDS                     # hw = rw, intr type, enable / mask
SWMOD_KINDS = ("RW",) + STORED_KINDS + FLAG_KINDS
SWACC_KINDS = ("RW", "RO") + STORED_KINDS + FLAG_KINDS
INTR_TYPES = ("", "posedge", "negedge", "bothedge")     # "" = level (SystemRDL default)
COUNTER_KINDS = ("RW", "RC")                            # counter: the bus writes it / a read clears it
COUNTER_FLAGS = ("counter", "incrsaturate", "decrsaturate", "overflow", "underflow")
COUNTER_INTS = ("incrvalue", "decrvalue")
COUNTER_THRESHOLDS = ("incrthreshold", "decrthreshold")
# SystemRDL swwe / swwel (3.3b batch E): fields whose bus write an enable can block
SWWE_KINDS = ("RW",) + STORED_KINDS + ("W1C", "W0C")
SWWE_REF_KINDS = ("RW", "RO") + STORED_KINDS           # kinds of a 1-bit field used as the enable
# Kinds whose read changes the field (the Debug Bridge must not poll them)
READ_SIDE_EFFECT_KINDS = ("RC", "RS")
# Write actions of an alias register's field on the primary register's field (SystemRDL alias):
# RW writes the value, W1S / W1C / W1T set / clear / invert where 1 is written, RO only reads
ALIAS_KINDS = ("RW", "W1S", "W1C", "W1T", "RO")
# SystemRDL regwidth (the bus access width is 32) and the kinds a wide register may hold (3.3b batch D)
REGWIDTHS = (32, 64, 128)
WIDE_KINDS = ("RW", "RO", "CONST")
TRIGGER_KINDS = ("RW", "RO", "PULSE")      # a 1-bit field used as a buffer trigger

VERILOG_KEYWORDS = set("""
always and assign automatic begin buf bufif0 bufif1 case casex casez cell cmos config deassign
default defparam design disable edge else end endcase endconfig endfunction endgenerate
endmodule endprimitive endspecify endtable endtask event for force forever fork function
generate genvar highz0 highz1 if ifnone incdir include initial inout input instance integer
join large liblist library localparam macromodule medium module nand negedge nmos nor
noshowcancelled not notif0 notif1 or output parameter pmos posedge primitive pull0 pull1
pulldown pullup pulsestyle_onevent pulsestyle_ondetect rcmos real realtime reg release
repeat rnmos rpmos rtran rtranif0 rtranif1 scalared showcancelled signed small specify
specparam strong0 strong1 supply0 supply1 table task time tran tranif0 tranif1 tri tri0
tri1 triand trior trireg unsigned use uwire vectored wait wand weak0 weak1 while wire wor
xnor xor logic bit byte int
""".split())
VHDL_KEYWORDS = set("""
abs access after alias all and architecture array assert attribute begin block body buffer
bus case component configuration constant disconnect downto else elsif end entity exit file
for function generate generic group guarded if impure in inertial inout is label library
linkage literal loop map mod nand new next nor not null of on open or others out package
port postponed procedure process pure range record register reject rem report return rol
ror select severity signal shared sla sll sra srl subtype then to transport type unaffected
units until use variable wait when while with xnor xor
""".split())


# ZipCPU modules the generated HDL needs: an IP or interconnect must not take their names
RESERVED_MODULES = {"axilxbar", "addrdecode", "skidbuffer", "easyaxil"}

VERSION_RE = re.compile(r"^\d+(\.\d+){0,3}([-+][0-9A-Za-z.]+)?$")


def version_key(v):
    """Sort key for versions like 1.2.10 or 2.0.0-beta."""
    head = re.split(r"[-+]", str(v), 1)[0]
    nums = [int(x) if x.isdigit() else 0 for x in head.split(".")]
    return nums + [0] * (4 - len(nums)), "-" not in str(v)


def bump_version(v):
    """1.2.3 -> 1.2.4 (last number + 1)."""
    head = re.split(r"[-+]", str(v or "1.0.0"), 1)[0]
    parts = [int(x) if x.isdigit() else 0 for x in head.split(".")] or [1, 0, 0]
    parts[-1] += 1
    return ".".join(str(x) for x in parts)


class SpecError(ValueError):
    pass


def swwe_in(v):
    """swwe / swwel as a file holds it (true: an input port, or a field name) -> "true" / name / ""."""
    return "true" if v is True else "" if v in (None, False, "") else str(v)


def swwe_out(v):
    return True if v == "true" else v


def parse_int(text):
    text = str(text).strip().replace("_", "")
    if not text:
        return 0
    return int(text, 0)


@dataclass
class FieldSpec:
    name: str
    lsb: int
    width: int = 1
    kind: str = "RW"
    reset: int = 0          # RW reset value / CONST value
    desc: str = ""
    irq: bool = False       # W1C: contributes to o_irq
    sync: bool = False      # RO: 2-FF synchronizer
    values: list = field(default_factory=list)   # model.EnumValue: value meanings
    fmt: str = ""           # data type / display format (numfmt.py); "" = auto
    # SystemRDL properties (3.3b batch B); software has precedence over the IP in the same clock
    hwset: bool = False     # i_<f>_hwset sets every bit of the field
    hwclr: bool = False     # i_<f>_hwclr clears it (hwset wins over hwclr)
    we: bool = False        # i_<f>_we loads i_<f> (wins over hwset / hwclr)
    swmod: bool = False     # o_<f>_swmod: one clock after a bus write (or a rclr / rset read) of the field
    swacc: bool = False     # o_<f>_swacc: one clock after a bus read or write of the field
    hw: str = ""            # "rw" on an event flag: its value is also an output (o_<f>)
    intr_type: str = ""     # event flag set by: "" level, posedge, negedge, bothedge of i_<f>
    irq_enable: str = ""    # SystemRDL enable: irq only where this field (FIELD or REG.FIELD, same width) is 1
    irq_mask: str = ""      # SystemRDL mask: irq only where this field is 0
    # SystemRDL counter (3.3b batch C) on an RW field (the bus writes its value) or an RC field (a read
    # clears it): its own register, o_<f> is its value; the bus has precedence over counting
    counter: bool = False
    incrvalue: int = 0      # added on i_<f>_incr (0 = 1, or no increment when decrvalue is set alone)
    decrvalue: int = 0      # subtracted on i_<f>_decr (0 = no decrement)
    incrsaturate: bool = False      # stop at the largest value instead of wrapping
    decrsaturate: bool = False      # stop at 0 instead of wrapping
    incrthreshold: Optional[int] = None   # o_<f>_incrthreshold: value >= this
    decrthreshold: Optional[int] = None   # o_<f>_decrthreshold: value <= this
    overflow: bool = False  # o_<f>_overflow: one clock after the counter wrapped up
    underflow: bool = False # o_<f>_underflow: one clock after the counter wrapped down
    # SystemRDL swwe / swwel (3.3b batch E): the bus writes the field only while the enable is 1 (swwe)
    # / 0 (swwel); "true": an input i_<f>_swwe / i_<f>_swwel, else FIELD or REG.FIELD (a 1-bit field);
    # a blocked write leaves the field as the IP's writes make it (no swmod)
    swwe: str = ""
    swwel: str = ""
    # IP editor metadata (kept on fields / unplaced fields; not part of HDL spec)
    mirror: str = ""        # read-only copy of BLOCK.REG.FIELD or REG.FIELD
    core_port: str = ""     # unplaced field originating from core.<port> (optionally with [msb:lsb])

    @property
    def counts_up(self):
        return self.counter and (self.incrvalue > 0 or self.decrvalue == 0)

    @property
    def counts_down(self):
        return self.counter and self.decrvalue > 0

    @property
    def incr_step(self):
        return self.incrvalue or 1

    @property
    def msb(self):
        return self.lsb + self.width - 1

    @property
    def mask(self):
        return ((1 << self.width) - 1) << self.lsb

    @property
    def bits(self):
        return f"[{self.lsb}]" if self.width == 1 else f"[{self.msb}:{self.lsb}]"

    def to_dict(self):
        d = {"name": self.name, "lsb": self.lsb, "width": self.width, "kind": self.kind,
             "reset": f"0x{self.reset:X}", "desc": self.desc}
        if self.irq:
            d["irq"] = True
        if self.sync:
            d["sync"] = True
        if self.values:
            d["values"] = [e.to_dict() for e in sorted(self.values, key=lambda e: e.value)]
        if self.fmt:
            d["fmt"] = self.fmt
        for k in ("hwset", "hwclr", "we", "swmod", "swacc"):
            if getattr(self, k):
                d[k] = True
        for k, attr in (("hw", "hw"), ("intr_type", "intr_type"), ("enable", "irq_enable"), ("mask", "irq_mask")):
            if getattr(self, attr):
                d[k] = getattr(self, attr)
        for k in COUNTER_FLAGS:
            if getattr(self, k):
                d[k] = True
        for k in COUNTER_INTS:
            if getattr(self, k):
                d[k] = getattr(self, k)
        for k in COUNTER_THRESHOLDS:
            if getattr(self, k) is not None:
                d[k] = getattr(self, k)
        for k in ("swwe", "swwel"):
            if getattr(self, k):
                d[k] = swwe_out(getattr(self, k))
        if self.mirror:
            d["mirror"] = self.mirror
        if self.core_port:
            d["core_port"] = self.core_port
        return d

    @staticmethod
    def from_dict(d, regwidth=32):
        from .filecheck import bits
        bits(d["lsb"], d.get("width", 1), str(d.get("name", "field")), regwidth)
        return FieldSpec(d["name"], int(d["lsb"]), int(d.get("width", 1)),
                         d.get("kind", "RW").upper(), parse_int(d.get("reset", 0)),
                         d.get("desc", ""), bool(d.get("irq", False)), bool(d.get("sync", False)),
                         [EnumValue.from_dict(e) for e in d.get("values", [])], d.get("fmt", ""),
                         *(bool(d.get(k, False)) for k in ("hwset", "hwclr", "we", "swmod", "swacc")),
                         *(str(d.get(k, "")) for k in ("hw", "intr_type", "enable", "mask")),
                         **{k: bool(d.get(k, False)) for k in COUNTER_FLAGS},
                         **{k: parse_int(d.get(k, 0)) for k in COUNTER_INTS},
                         **{k: (parse_int(d[k]) if d.get(k) is not None else None) for k in COUNTER_THRESHOLDS},
                         swwe=swwe_in(d.get("swwe")), swwel=swwe_in(d.get("swwel")),
                         mirror=str(d.get("mirror", "") or ""),
                         core_port=str(d.get("core_port", "") or ""))


@dataclass
class RegSpec:
    name: str
    offset: int
    desc: str = ""
    wr_strobe: bool = False
    rd_strobe: bool = False
    fields: List[FieldSpec] = field(default_factory=list)
    alias: str = ""         # SystemRDL alias: name of the primary register whose fields this one
                            # reads and writes; its fields have the names and bits of the primary's
                            # fields and an ALIAS_KINDS kind (the write action); no storage of its own
    # SystemRDL wide register (3.3b batch D): regwidth > 32 (the bus access width) takes regwidth / 32
    # words from the offset up; its fields may cross the 32-bit words. buffer_writes: words below the
    # top one are held in a write buffer, a write of the top (highest address) word commits the whole
    # register in that clock (only the bytes written since the last commit change). buffer_reads: a
    # read of the lowest word returns it as it is and latches the words above, which then read the
    # latched value (SystemRDL / PeakRDL default triggers)
    regwidth: int = 32
    buffer_writes: bool = False
    buffer_reads: bool = False
    # PeakRDL wbuffer_trigger / rbuffer_trigger: "" = the register itself (as above); "true" = an input
    # i_<reg>_wbuffer_trigger / i_<reg>_rbuffer_trigger; REG = a write of REG's top word / a read of its
    # lowest word; FIELD or REG.FIELD = a 1-bit field of another register while it is 1. With a trigger
    # every word goes through the buffer (a 32-bit register too): a write is held until the trigger
    # commits the bytes written since the last commit; the trigger latches the whole register, which
    # then reads the latched value. A write in the trigger clock waits for the next trigger.
    wbuffer_trigger: str = ""
    rbuffer_trigger: str = ""
    # SystemRDL external (3.3b batch F, PeakRDL-regblock's external interface): no storage here; a bus
    # access gives a request o_<reg>_req (o_<reg>_req_is_wr, o_<reg>_wr_data, o_<reg>_wr_biten) and
    # waits for the IP's i_<reg>_rd_ack (with i_<reg>_rd_data) / i_<reg>_wr_ack, in that clock or later;
    # one external access at a time. A register without RW fields has no write side (a write gets no
    # request and is answered at once). Its fields (RW / RO) only describe the bits.
    external: bool = False
    # SystemRDL mem (3.3b batch F): mementries > 0 makes an external register a memory window of
    # mementries 32-bit entries (a power of two, the offset a multiple of the window size); the IP also
    # gets o_<reg>_addr, the byte address of the entry in the window (PeakRDL's addr)
    mementries: int = 0

    @property
    def index(self):
        return self.offset // 4

    @property
    def words(self):
        return max(1, self.regwidth // 32)

    @property
    def slots(self):
        """Word addresses taken (a memory window: its entries)."""
        return self.mementries or self.words

    @property
    def mem_aw(self):
        """Bits of o_<reg>_addr, the byte address in a memory window (0: not a memory window)."""
        return (self.mementries - 1).bit_length() + 2 if self.mementries else 0

    @property
    def wordwise(self):
        """Generated word by word (a wide or a buffered register, _wide_logic)."""
        return self.words > 1 or self.buffer_writes or self.buffer_reads

    def kinds(self):
        return {f.kind for f in self.fields}

    @property
    def sw_writable(self):
        """A bus write can change something (err_if_bad_rw: a write of a register without is an error)."""
        return bool(self.alias) or any(f.kind in SW_WRITE_KINDS or f.counter for f in self.fields)

    @property
    def sw_readable(self):
        """A bus read returns something (err_if_bad_rw: a read of a register without is an error)."""
        return bool(self.alias) or any(f.kind != "PULSE" for f in self.fields)

    @property
    def access(self):
        """Access type for the debug application."""
        k = self.kinds()
        if k and k <= {"RO", "CONST"}:
            return "RO"
        if k and k <= {"PULSE"}:
            return "WO"
        return "RW"

    @property
    def reset_value(self):
        v = 0
        if self.alias:
            return v
        for f in self.fields:
            if f.kind in ("RW", "CONST") + STORED_KINDS or f.counter:
                v |= (f.reset << f.lsb) & f.mask
        return v

    def mask_of(self, *kinds):
        """Bits of the fields of these kinds (0 for an alias register: its kinds are write actions
        on the primary's fields, see alias_mask)."""
        m = 0
        if self.alias:
            return m
        for f in self.fields:
            if ("COUNTER" in kinds) if f.counter else (f.kind in kinds):
                m |= f.mask
        return m

    def alias_mask(self, *kinds):
        """Bits of an alias register's fields with these write actions."""
        return sum(f.mask for f in self.fields if f.kind in kinds) if self.alias else 0

    def read_side_effect(self):
        """Reading the register changes something (Debug Bridge: never polled)."""
        return self.rd_strobe or self.external or bool(self.mask_of(*READ_SIDE_EFFECT_KINDS))

    def to_dict(self):
        d = {"name": self.name, "offset": f"0x{self.offset:02X}", "desc": self.desc,
             "fields": [f.to_dict() for f in sorted(self.fields, key=lambda f: f.lsb)]}
        if self.wr_strobe:
            d["wr_strobe"] = True
        if self.rd_strobe:
            d["rd_strobe"] = True
        if self.alias:
            d["alias"] = self.alias
        if self.regwidth != 32:
            d["regwidth"] = self.regwidth
        for k in ("buffer_writes", "buffer_reads"):
            if getattr(self, k):
                d[k] = True
        for k in ("wbuffer_trigger", "rbuffer_trigger"):
            if getattr(self, k):
                d[k] = swwe_out(getattr(self, k))
        if self.external:
            d["external"] = True
        if self.mementries:
            d["mementries"] = self.mementries
        return d

    @staticmethod
    def from_dict(d):
        rw = int(d.get("regwidth", 32))
        if rw not in REGWIDTHS:
            raise SpecError(tr("{0}: regwidth must be one of {1}").format(d.get("name", "?"), ", ".join(map(str, REGWIDTHS))))
        return RegSpec(d["name"], parse_int(d["offset"]), d.get("desc", ""),
                       bool(d.get("wr_strobe", False)), bool(d.get("rd_strobe", False)),
                       [FieldSpec.from_dict(f, rw) for f in d.get("fields", [])], str(d.get("alias", "")),
                       rw, bool(d.get("buffer_writes", False)), bool(d.get("buffer_reads", False)),
                       swwe_in(d.get("wbuffer_trigger")), swwe_in(d.get("rbuffer_trigger")),
                       bool(d.get("external", False)), int(d.get("mementries", 0)))


@dataclass
class ModuleSpec:
    """Register map of one IP. It has no address: the IP is placed in a project's address map;
    outputs that need an address (testbench, Excel) take it as an argument; the C header is made from
    the address map (cheader.py)."""
    module: str = "my_ip_axil"
    desc: str = ""
    registers: List[RegSpec] = field(default_factory=list)
    packed: bool = True     # also write <module>_pk.v: HDL Designer wrapper with SLAVE_AXI_REQ/RSP ports
    version: str = "1.0.0"  # IP version (written into the generated files and the IP library)
    unplaced: List[FieldSpec] = field(default_factory=list)   # bit fields not in a register yet
                            # (e.g. imported from the ports of the IP core); not part of the HDL
    panel: str = ""         # IP interface id (axil_studio.interfaces); "" = none
    # PeakRDL-regblock err_if_bad_addr / err_if_bad_rw (3.3b batch F): SLVERR for an access of an
    # unused offset / a write of a register with nothing to write or a read of one with nothing to read
    err_if_bad_addr: bool = False
    err_if_bad_rw: bool = False

    # -------------------------------------------------------------- persistence
    def to_dict(self):
        return {"format": SPEC_FORMAT, "version": 1, "module": self.module,
                "desc": self.desc, "packed": self.packed, "ip_version": self.version,
                "registers": [r.to_dict() for r in sorted(self.registers, key=lambda r: r.offset)],
                **({"unplaced": [f.to_dict() for f in self.unplaced]} if self.unplaced else {}),
                **({"panel": self.panel} if self.panel else {}),
                **({"err_if_bad_addr": True} if self.err_if_bad_addr else {}),
                **({"err_if_bad_rw": True} if self.err_if_bad_rw else {})}

    @staticmethod
    def from_dict(d):
        if d.get("format") != SPEC_FORMAT:
            raise SpecError(tr("This file is not a register spec"))
        # older files also hold "base": not part of a register map any more, ignored
        return ModuleSpec(d.get("module", "my_ip_axil"), d.get("desc", ""),
                          [RegSpec.from_dict(r) for r in d.get("registers", [])],
                          bool(d.get("packed", True)), str(d.get("ip_version", "1.0.0")),
                          [FieldSpec.from_dict(f) for f in d.get("unplaced", [])], str(d.get("panel", "")),
                          bool(d.get("err_if_bad_addr", False)), bool(d.get("err_if_bad_rw", False)))

    def save(self, path):
        write_json(path, self.to_dict(), ensure_ascii=True)

    @staticmethod
    def load(path):
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        from .filecheck import check_regspec, guard
        return guard(tr("register spec"), lambda: check_regspec(data, "spec"))

    # -------------------------------------------------------------- derived
    @property
    def regs(self):
        return sorted(self.registers, key=lambda r: r.offset)

    @property
    def reg_aw(self):
        """Word-address bits needed to decode every register."""
        top = max((r.index + r.slots - 1 for r in self.registers), default=0)
        return max(1, top.bit_length())

    @property
    def min_addr_width(self):
        return self.reg_aw + 2

    @property
    def span(self):
        return 4 << self.reg_aw

    def has_irq(self):
        return any(f.irq for r in self.registers for f in r.fields)

    @property
    def externals(self):
        return [r for r in self.regs if r.external]

    @property
    def has_err(self):
        return self.err_if_bad_addr or self.err_if_bad_rw

    # -------------------------------------------------------------- validation
    def validate(self, hdl_only=False):
        """Return a list of error strings (empty when the spec is usable). hdl_only: only what the
        HDL needs (no IP version check: the version is not part of the HDL spec)."""
        errs = []
        ident = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")

        def check_name(name, what):
            if not ident.match(name or ""):
                errs.append(tr("{0} '{1}': must start with a letter and contain only letters, digits and _").format(what, name))
            elif name.lower() in VERILOG_KEYWORDS or name.lower() in VHDL_KEYWORDS:
                errs.append(tr("{0} '{1}': cannot be a Verilog/VHDL keyword").format(what, name))
            elif "__" in name or name.endswith("_"):
                errs.append(tr("{0} '{1}': must not contain '__' or end with '_' (VHDL compatibility)").format(what, name))

        check_name(self.module, tr("Module name"))
        if (self.module or "").lower() in RESERVED_MODULES or (self.module or "").lower().removesuffix("_pk") \
                in RESERVED_MODULES:
            errs.append(tr("Module name '{0}': clashes with ZipCPU {1}.v").format(self.module, self.module.lower().removesuffix('_pk')))
        if not hdl_only and not VERSION_RE.match(self.version or ""):
            errs.append(tr("Version '{0}': use digits and dots, e.g. 1.0.0 (a suffix like -beta is allowed)").format(self.version))
        if not self.registers:
            errs.append(tr("At least one register is needed"))
        seen_regs, seen_offs = set(), {}
        # names easyaxil.v / the generated logic already use: an IP port must not take them
        ports = {"i_reset": tr("easyaxil's internal reset signal"), "o_irq": tr("interrupt output (o_irq)")}
        for r in self.registers:
            check_name(r.name, "Register")
            if r.name.upper() in seen_regs:
                errs.append(tr("Register name used twice: {0}").format(r.name))
            seen_regs.add(r.name.upper())
            if r.offset % 4 or r.offset < 0:
                errs.append(tr("{0}: offset must be a multiple of 4 (0x{1:X})").format(r.name, r.offset))
            elif r.offset >= 0x100000000:
                errs.append(tr("{0}: offset 0x{1:X} does not fit in 32 bits").format(r.name, r.offset))
            for k in range(r.slots):        # a wide register / memory window takes every word up to its top one
                o = r.offset + 4 * k
                if o in seen_offs:
                    errs.append(tr("{0}: offset 0x{1:02X} is the same as {2}").format(r.name, o, seen_offs[o]))
                seen_offs[o] = r.name
            errs.extend(self._wide_errors(r))
            errs.extend(self._external_errors(r))
            if not r.fields:
                errs.append(tr("{0}: at least one bit field is needed").format(r.name))
            if r.alias:
                errs.extend(self._alias_errors(r))
            used, seen_f = 0, set()
            pulse_bits, read_bits = 0, 0   # a PULSE field may share bits with one RO field
            for f in r.fields:
                where = f"{r.name}.{f.name}"
                check_name(f.name, tr("Bit field"))
                if f.name.upper() in seen_f:
                    errs.append(tr("{0}: bit field name used twice: {1}").format(r.name, f.name))
                seen_f.add(f.name.upper())
                if f.kind not in (ALIAS_KINDS if r.alias else KINDS):
                    errs.append(tr("{0}: unknown type {1}").format(where, f.kind))
                if not (0 <= f.lsb and f.width >= 1 and f.msb < r.regwidth):
                    errs.append(tr("{0}: bit field must stay within {1} bits ({2})").format(where, r.regwidth, f.bits))
                    continue
                shared = not r.alias and ((f.kind == "PULSE" and not (pulse_bits & f.mask)
                                           and (read_bits & f.mask) == (used & f.mask))
                                          or (f.kind == "RO" and not (read_bits & f.mask)
                                              and (pulse_bits & f.mask) == (used & f.mask)))
                if used & f.mask and not shared:
                    errs.append(tr("{0}: overlaps another bit field").format(where))
                used |= f.mask
                if f.kind == "PULSE":
                    pulse_bits |= f.mask
                elif f.kind == "RO":
                    read_bits |= f.mask
                if f.reset >> f.width:
                    errs.append(tr("{0}: reset / constant value does not fit in {1} bits").format(where, f.width))
                if f.reset and (r.alias or f.kind not in ("RW", "CONST") + STORED_KINDS):
                    errs.append(tr("{0}: a reset value is only used by RW, W1S, W1T, RS and CONST").format(where))
                if f.irq and (r.alias or f.kind not in ("W1C",) + STICKY_KINDS):
                    errs.append(tr("{0}: IRQ can only be used on W1C, W0C and RC bit fields").format(where))
                if f.sync and f.kind != "RO":
                    errs.append(tr("{0}: a synchronizer can only be used on RO bit fields").format(where))
                errs.extend(self._property_errors(r, f, where))
                seen_v = set()
                for e in f.values:
                    if e.value < 0 or e.value >> f.width:
                        errs.append(tr("{0}: value 0x{1:X} in the value table does not fit in {2} bits").format(where, e.value, f.width))
                    if e.value in seen_v:
                        errs.append(tr("{0}: value 0x{1:X} appears twice in the value table").format(where, e.value))
                    seen_v.add(e.value)
                if f.kind in KINDS and not r.alias:
                    for p in port_names(r, f):
                        if p in ports:
                            errs.append(tr("{0}: port name '{1}' clashes with {2}").format(where, p, ports[p]))
                        ports[p] = where
            for _, _, p, _ in reg_ports(r):
                if p in ports:
                    errs.append(tr("{0}: port name '{1}' clashes").format(r.name, p))
                ports[p] = r.name
            if r.rd_strobe and not r.kinds() - {"PULSE"}:
                errs.append(tr("{0}: a read strobe is meaningless on a register with nothing to read").format(r.name))
        return errs

    def _wide_errors(self, r):
        """A SystemRDL wide register and the read / write buffers (3.3b batch D)."""
        errs = []
        if r.regwidth not in REGWIDTHS:
            return [tr("{0}: regwidth must be one of {1}").format(r.name, ", ".join(map(str, REGWIDTHS)))]
        for k, on, flag in (("wbuffer_trigger", r.buffer_writes, "buffer_writes"),
                            ("rbuffer_trigger", r.buffer_reads, "buffer_reads")):
            t = getattr(r, k)
            if t and not on:
                errs.append(tr("{0}: {1} needs {2}").format(r.name, k, flag))
            if t and t != "true" and self.trigger_reg(r, t) is None:
                hit = self.ref_field(r, t)
                f = hit[1] if hit else None
                if hit is None or hit[0] is r or hit[0].alias or hit[0].wordwise or f.width != 1 \
                        or f.kind not in TRIGGER_KINDS or f.counter or f.swwe or f.swwel \
                        or f.hwset or f.hwclr or f.we:
                    errs.append(tr("{0}: {1} '{2}' must be another register or a plain 1-bit RW, RO or PULSE field of another register").format(r.name, k, t))
        if r.regwidth == 32 and ((r.buffer_writes and not r.wbuffer_trigger) or (r.buffer_reads and not r.rbuffer_trigger)):
            errs.append(tr("{0}: a buffered 32-bit register needs wbuffer_trigger / rbuffer_trigger").format(r.name))
        if not r.wordwise:
            return errs
        if r.alias or r.wr_strobe or r.rd_strobe:
            errs.append(tr("{0}: a wide register cannot be an alias or have access strobes").format(r.name))
        for f in r.fields:
            plain = not (f.irq or f.sync or f.hwset or f.hwclr or f.we or f.swmod or f.swacc or f.hw
                         or f.intr_type or f.irq_enable or f.irq_mask or f.counter)
            if f.kind not in WIDE_KINDS or not plain:
                errs.append(tr("{0}.{1}: a wide register holds only RW, RO and CONST fields without properties").format(r.name, f.name))
        if r.buffer_writes and not r.mask_of("RW"):
            errs.append(tr("{0}: buffer_writes needs an RW field").format(r.name))
        names = {x.name.upper() for x in self.registers}
        for k in range(r.words):         # the word registers of the project's register map (word_regs)
            if f"{r.name}_{k}".upper() in names:
                errs.append(tr("{0}: the name of its word {1} ({0}_{1}) is already a register").format(r.name, k))
        return errs

    def _external_errors(self, r):
        """A SystemRDL external register (3.3b batch F): 32 bits, RW / RO fields without properties,
        no alias, strobes or buffers, nothing else refers to it."""
        errs = []
        if r.mementries:
            n = r.mementries
            if not r.external:
                errs.append(tr("{0}: a memory window (mementries) is external").format(r.name))
            if n < 2 or n & (n - 1) or r.offset % (4 * n):
                errs.append(tr("{0}: mementries must be a power of two (2 or more) and the offset a multiple of "
                               "the window size (0x{1:X})").format(r.name, 4 * n))
        if not r.external:
            if r.alias and any(p.external and p.name.upper() == r.alias.upper() for p in self.registers):
                errs.append(tr("{0}: an alias of an external register is not supported").format(r.name))
            return errs
        if r.alias or r.regwidth != 32 or r.buffer_writes or r.buffer_reads or r.wr_strobe or r.rd_strobe:
            errs.append(tr("{0}: an external register is 32 bits, without alias, access strobes or buffers").format(r.name))
        for f in r.fields:
            plain = not (f.irq or f.sync or f.hwset or f.hwclr or f.we or f.swmod or f.swacc or f.hw
                         or f.intr_type or f.irq_enable or f.irq_mask or f.counter or f.swwe or f.swwel)
            if f.kind not in ("RW", "RO") or not plain:
                errs.append(tr("{0}.{1}: an external register holds only RW and RO fields without properties").format(r.name, f.name))
        return errs

    def _alias_errors(self, r):
        """An alias register: its primary exists and is no alias; every field names a primary
        field with the same bits; a write action needs a field the bus can write (RW, W1S, W1T, RS)."""
        errs = []
        prim = next((p for p in self.registers if p.name.upper() == r.alias.upper()), None)
        if prim is None or prim is r:
            return [tr("{0}: alias of an unknown register '{1}'").format(r.name, r.alias)]
        if prim.alias:
            return [tr("{0}: alias of an alias register ({1})").format(r.name, prim.name)]
        for f in r.fields:
            pf = next((p for p in prim.fields if p.name.upper() == f.name.upper()), None)
            where = f"{r.name}.{f.name}"
            if pf is None:
                errs.append(tr("{0}: {1} has no bit field of this name").format(where, prim.name))
            elif (pf.lsb, pf.width) != (f.lsb, f.width):
                errs.append(tr("{0}: bits {1} differ from {2}.{3} {4}").format(where, f.bits, prim.name, pf.name, pf.bits))
            elif f.kind != "RO" and pf.kind not in ("RW",) + STORED_KINDS:
                errs.append(tr("{0}: an alias can only write a field of type RW, W1S, W1T or RS").format(where))
        return errs

    def _property_errors(self, r, f, where):
        """The SystemRDL properties of batch B on field f of register r."""
        errs = []
        if (f.hwset or f.hwclr or f.we) and (r.alias or f.kind not in HW_WRITE_KINDS):
            errs.append(tr("{0}: hwset / hwclr / we can only be used on RW, W1S, W1T and RS bit fields").format(where))
        if f.swmod and (r.alias or f.kind not in SWMOD_KINDS):
            errs.append(tr("{0}: swmod can only be used on bit fields the bus writes or a read changes").format(where))
        if f.swacc and (r.alias or f.kind not in SWACC_KINDS):
            errs.append(tr("{0}: swacc cannot be used on PULSE and CONST bit fields").format(where))
        if f.hw not in ("", "rw") or (f.hw and (r.alias or f.kind not in FLAG_KINDS)):
            errs.append(tr("{0}: hw = rw can only be used on W1C, W0C and RC bit fields").format(where))
        if f.intr_type not in INTR_TYPES or (f.intr_type and (r.alias or f.kind not in FLAG_KINDS)):
            errs.append(tr("{0}: an interrupt type (posedge, negedge, bothedge) can only be used on W1C, W0C and RC bit fields").format(where))
        errs.extend(self._counter_errors(r, f, where))
        if f.swwe or f.swwel:
            if f.swwe and f.swwel:
                errs.append(tr("{0}: use swwe or swwel, not both").format(where))
            if r.alias or r.words > 1 or f.counter or f.kind not in SWWE_KINDS:
                errs.append(tr("{0}: swwe / swwel can only be used on RW, W1S, W1T, RS, W1C and W0C bit fields (not a counter)").format(where))
            ref = f.swwe or f.swwel
            if ref != "true":
                hit = self.ref_field(r, ref)
                if hit is None:
                    errs.append(tr("{0}: swwe / swwel '{1}' is not a bit field").format(where, ref))
                elif hit[0].alias or hit[0].words > 1 or hit[1].width != 1 or hit[1].kind not in SWWE_REF_KINDS \
                        or hit[1].counter or hit[1] is f:
                    errs.append(tr("{0}: swwe / swwel '{1}' must be another 1-bit RW, RO, W1S, W1T or RS bit field").format(where, ref))
        if f.irq_enable or f.irq_mask:
            if f.irq_enable and f.irq_mask:
                errs.append(tr("{0}: use enable or mask, not both").format(where))
            if not f.irq:
                errs.append(tr("{0}: enable / mask need IRQ").format(where))
            ref = f.irq_enable or f.irq_mask
            hit = self.ref_field(r, ref)
            if hit is None:
                errs.append(tr("{0}: enable / mask '{1}' is not a bit field").format(where, ref))
            elif hit[0].alias or hit[0].words > 1 or hit[1].kind not in HW_WRITE_KINDS or hit[1].width != f.width:
                errs.append(tr("{0}: enable / mask '{1}' must be an RW, W1S, W1T or RS bit field of {2} bits").format(where, ref, f.width))
        return errs

    def _counter_errors(self, r, f, where):
        errs = []
        top = (1 << f.width) - 1
        used = [k for k in COUNTER_FLAGS[1:] + COUNTER_INTS if getattr(f, k)] + \
            [k for k in COUNTER_THRESHOLDS if getattr(f, k) is not None]
        if not f.counter:
            if used:
                errs.append(tr("{0}: {1} needs counter").format(where, ", ".join(used)))
            return errs
        if r.alias or f.kind not in COUNTER_KINDS:
            errs.append(tr("{0}: a counter must be an RW or RC bit field").format(where))
        if f.hwset or f.hwclr or f.we or f.irq or f.sync or f.hw or f.intr_type:
            errs.append(tr("{0}: a counter cannot use hwset, hwclr, we, irq, sync, hw or an interrupt type").format(where))
        if f.kind == "RC" and f.reset:
            errs.append(tr("{0}: a counter cleared by a read starts at 0").format(where))
        for k in COUNTER_INTS:
            if not 0 <= getattr(f, k) <= top:
                errs.append(tr("{0}: {1} must be between 0 and {2}").format(where, k, top))
        for k in COUNTER_THRESHOLDS:
            v = getattr(f, k)
            if v is not None and not 0 <= v <= top:
                errs.append(tr("{0}: {1} must be between 0 and {2}").format(where, k, top))
        if (f.incrsaturate or f.overflow or f.incrthreshold is not None) and not f.counts_up:
            errs.append(tr("{0}: incrsaturate / incrthreshold / overflow need a counter that counts up").format(where))
        if (f.decrsaturate or f.underflow or f.decrthreshold is not None) and not f.counts_down:
            errs.append(tr("{0}: decrsaturate / decrthreshold / underflow need decrvalue").format(where))
        if f.overflow and f.incrsaturate or f.underflow and f.decrsaturate:
            errs.append(tr("{0}: a saturating counter does not wrap (overflow / underflow)").format(where))
        for al in self.registers:
            if al.alias and al.alias.upper() == r.name.upper():
                af = next((g for g in al.fields if g.name.upper() == f.name.upper()), None)
                if af is not None and af.kind != "RO":
                    errs.append(tr("{0}: an alias ({1}) cannot write a counter").format(where, al.name))
        return errs

    def trigger_reg(self, r, text):
        """The register (not r) a buffer trigger names, or None (a field or an input)."""
        if "." in text or text == "true":
            return None
        return next((p for p in self.registers if p.name.upper() == text.upper() and p is not r and not p.alias
                     and not p.external), None)

    def ref_field(self, r, text):
        """(register, field) named by FIELD (in register r) or REG.FIELD, or None."""
        reg_name, _, f_name = text.rpartition(".")
        reg = r if not reg_name else next((p for p in self.registers if p.name.upper() == reg_name.upper()), None)
        if reg is None or reg.external:          # an external register's fields have no value here
            return None
        f = next((g for g in reg.fields if g.name.upper() == f_name.upper()), None)
        return (reg, f) if f is not None else None

    def primary(self, r):
        """The primary register of an alias register."""
        return next(p for p in self.registers if p.name.upper() == r.alias.upper())


def fbase(reg, f):
    """Signal stem: a field named like its register maps to the bare register name."""
    if f.name.upper() == reg.name.upper():
        return reg.name.lower()
    return f"{reg.name.lower()}_{f.name.lower()}"


def port_names(reg, f):
    return [p for p, _w, _c in field_ports(reg, f)]


def reg_ports(r):
    """(direction, width, name, comment) of the ports of register r itself (not of its fields)."""
    n, ports = r.name.lower(), []
    if r.wr_strobe:
        ports.append(("output", 1, f"o_{n}_wr", f"{r.name} write strobe"))
    if r.rd_strobe:
        ports.append(("output", 1, f"o_{n}_rd", f"{r.name} read strobe"))
    for k in ("wbuffer_trigger", "rbuffer_trigger"):
        if getattr(r, k) == "true":
            ports.append(("input", 1, f"i_{n}_{k}",
                          f"{r.name} {'commits the write buffer' if k[0] == 'w' else 'latches the read buffer'}"))
    if r.external:
        ports += [("output", 1, f"o_{n}_req", f"{r.name} external: access request"),
                  ("output", 1, f"o_{n}_req_is_wr", f"{r.name} external: 1 = write")]
        if r.mementries:
            ports.append(("output", r.mem_aw, f"o_{n}_addr",
                          f"{r.name} external: byte address in the window ({r.mementries} entries)"))
        if r.mask_of("RW"):
            ports += [("output", 32, f"o_{n}_wr_data", f"{r.name} external: write data"),
                      ("output", 32, f"o_{n}_wr_biten", f"{r.name} external: write bit enables")]
        ports += [("input", 1, f"i_{n}_rd_ack", f"{r.name} external: read done"),
                  ("input", 32, f"i_{n}_rd_data", f"{r.name} external: read data (with rd_ack)")]
        if r.mask_of("RW"):
            ports.append(("input", 1, f"i_{n}_wr_ack", f"{r.name} external: write done"))
    return ports


def field_ports(reg, f):
    """(name, width, comment) of the IP-side ports of a field (an alias or external register has none)."""
    if reg.alias or reg.external:
        return []
    base = fbase(reg, f)
    main = {"RW": [f"o_{base}"], "PULSE": [f"o_{base}"], "RO": [f"i_{base}"],
            "W1C": [f"i_{base}"], "CONST": [], "W1S": [f"o_{base}"], "W1T": [f"o_{base}"],
            "RS": [f"o_{base}"], "W0C": [f"i_{base}"], "RC": [f"i_{base}"]}[f.kind]
    if f.counter:
        ports = [(f"o_{base}", f.width, "counter value")]
        if f.counts_up:
            ports.append((f"i_{base}_incr", 1, f"counter + {f.incr_step}"))
        if f.counts_down:
            ports.append((f"i_{base}_decr", 1, f"counter - {f.decrvalue}"))
        for k in ("incrthreshold", "decrthreshold"):
            if getattr(f, k) is not None:
                ports.append((f"o_{base}_{k}", 1, f"counter {'>=' if k[0] == 'i' else '<='} {getattr(f, k)}"))
        for k in ("overflow", "underflow"):
            if getattr(f, k):
                ports.append((f"o_{base}_{k}", 1, f"{k} strobe"))
        if f.swmod:
            ports.append((f"o_{base}_swmod", 1, "swmod strobe"))
        if f.swacc:
            ports.append((f"o_{base}_swacc", 1, "swacc strobe"))
        return ports
    ports = [(p, f.width, "") for p in main]
    if f.kind in FLAG_KINDS and f.hw == "rw":
        ports.append((f"o_{base}", f.width, "flag value"))
    if f.kind in HW_WRITE_KINDS:
        if f.we:
            ports += [(f"i_{base}", f.width, "value loaded by we"), (f"i_{base}_we", 1, "hardware write enable")]
        if f.hwset:
            ports.append((f"i_{base}_hwset", 1, "hardware set"))
        if f.hwclr:
            ports.append((f"i_{base}_hwclr", 1, "hardware clear"))
    if f.swwe == "true":
        ports.append((f"i_{base}_swwe", 1, "bus write enable"))
    if f.swwel == "true":
        ports.append((f"i_{base}_swwel", 1, "bus write enable, active low"))
    if f.swmod:
        ports.append((f"o_{base}_swmod", 1, "swmod strobe"))
    if f.swacc:
        ports.append((f"o_{base}_swacc", 1, "swacc strobe"))
    return ports


def _vw(width):
    return "      " if width == 1 else f"[{width - 1}:0]".ljust(6)


def _hex(width, value):
    return f"{width}'h{value:X}"


# ============================================================================
# Verilog wrapper
# ============================================================================
EASYAXIL = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                        "hdl", "easyaxil.v")


def _template_cut(text, start, end, what):
    """(before, after) around the template part from `start` up to (not including) `end`."""
    i = text.find(start)
    j = text.find(end, i + len(start)) if i >= 0 else -1
    if i < 0 or j < 0:
        raise SpecError(tr("easyaxil.v template: expected section not found: {0}").format(what))
    return text[:i], text[j:]


def _template_replace(text, old, new, what):
    if text.count(old) != 1:
        raise SpecError(tr("easyaxil.v template: expected line not found: {0}").format(what))
    return text.replace(old, new)


def gen_verilog(spec: ModuleSpec, template=EASYAXIL):
    """The IP: ZipCPU wb2axip rtl/easyaxil.v with only the changes easyaxil is meant for
    (module name, address width, IP-side ports, the "AXI-lite register logic" section), plus
    `localparam C_AXI_DATA_WIDTH` written as `parameter` (Verilog-2005), a default branch in
    the read case and the r0..r3 formal register checks left out. The AXI handshake (with and
    without skidbuffers), apply_wstrb and the remaining formal properties are unchanged."""
    errs = spec.validate(hdl_only=True)
    if errs:
        raise SpecError("\n".join(errs))
    with open(template, encoding="utf-8") as fh:
        t = fh.read()
    m, aw = spec.module, spec.reg_aw
    regs = spec.regs

    # ---------------------------------------------------------------- header
    H = ["////////////////////////////////////////////////////////////////////////////////",
         f"// Module      : {m}",
         "// Description : AXI4-Lite register file (made from its HDL spec, <module>.hdlspec.json:",
         "//               only the data that changes this code; see the register map document for",
         "//               descriptions and versions)",
         "//",
         "// Generated by AXIL Studio (axilgen) from ZipCPU wb2axip rtl/easyaxil.v; the",
         "// original header follows. Changes to easyaxil.v, all in the places easyaxil",
         "// leaves to the user:",
         "//   - module name, C_AXI_ADDR_WIDTH default, the IP-side ports",
         "//   - \"AXI-lite register logic\": the registers of this IP instead of r0..r3;",
         f"//     word address bits [{aw + 1}:2] are decoded (the map repeats every 0x{spec.span:X} bytes),",
         "//     unused offsets read 0 (default branch of the read case)",
         "//   - C_AXI_DATA_WIDTH: `localparam` in the parameter list (SystemVerilog only)",
         "//     written as `parameter` for Verilog-2005 tools. Do not override it.",
         "//   - formal: the r0..r3 register checks are left out (faxil_slave checks kept)",
         "// With OPT_SKIDBUFFER=1 skidbuffer.v (wb2axip) is needed.",
         "//",
         "// Register map"]
    if spec.has_err:
        H.insert(-1, "// Error responses (SLVERR): " + ", ".join(
            k for k in ("err_if_bad_addr", "err_if_bad_rw") if getattr(spec, k)))
        H.insert(-1, "//")
    for r in regs:
        strobes = (" wr_strobe" if r.wr_strobe else "") + (" rd_strobe" if r.rd_strobe else "") + \
                  (f" alias of {r.alias}" if r.alias else "") + \
                  (f" regwidth {r.regwidth}" if r.words > 1 else "") + \
                  (" buffer_writes" if r.buffer_writes else "") + (" buffer_reads" if r.buffer_reads else "") + \
                  "".join(f" {k} = {getattr(r, k)}" for k in ("wbuffer_trigger", "rbuffer_trigger") if getattr(r, k)) + \
                  (" external" if r.external else "") + (f" mementries {r.mementries}" if r.mementries else "")
        H.append(f"//   0x{r.offset:02X}  {r.name:<16} {r.access}{strobes}")
        for f in sorted(r.fields, key=lambda f: -f.lsb):
            extra = (" irq" if f.irq else "") + (" sync" if f.sync else "")
            H.append(f"//          {f.bits:<8} {f.name:<16} {f.kind:<5}{extra}".rstrip())
    H.append("////////////////////////////////////////////////////////////////////////////////")

    # ---------------------------------------------------------------- module, parameters, ports
    t = _template_replace(t, "module\teasyaxil #(", f"module\t{m} #(", "module")
    t = _template_replace(t, "\t\tparameter\tC_AXI_ADDR_WIDTH = 4,",
                          f"\t\tparameter\tC_AXI_ADDR_WIDTH = 32,\t// >= {spec.min_addr_width}", "C_AXI_ADDR_WIDTH")
    t = _template_replace(t, "\t\tlocalparam\tC_AXI_DATA_WIDTH = 32,",
                          "\t\tparameter\tC_AXI_DATA_WIDTH = 32,\t// localparam in easyaxil.v; do not override",
                          "C_AXI_DATA_WIDTH")
    ports = _user_ports(spec)
    if ports:
        rows = ["\t\t// }}}", "\t\t// IP side", "\t\t// {{{"]
        for i, (direction, width, name, comment) in enumerate(ports):
            sep = "," if i < len(ports) - 1 else ""
            rows.append(f"\t\t{direction}\twire\t{_vw(width).strip():<12}\t{name}{sep}\t// {comment}")
        t = _template_replace(t, "\t\toutput\twire\t[1:0]\t\t\t\tS_AXI_RRESP\n",
                              "\t\toutput\twire\t[1:0]\t\t\t\tS_AXI_RRESP,\n" + "\n".join(rows) + "\n",
                              "S_AXI_RRESP")

    # ---------------------------------------------------------------- declarations
    def sel(addr):
        return f"{addr}[REG_AW-1:0]"

    def idx(r, k=0):
        return f"{aw}'d{r.index + k}"

    wide = [r for r in regs if r.wordwise]
    regs = [r for r in regs if not r.wordwise]

    rw = [r for r in regs if r.mask_of("RW")]
    pulse = [r for r in regs if r.mask_of("PULSE")]
    w1c = [r for r in regs if r.mask_of("W1C")]
    stored = [r for r in regs if r.mask_of(*STORED_KINDS)]
    sticky = [r for r in regs if r.mask_of(*STICKY_KINDS)]
    aliases = [r for r in regs if r.alias]
    n = lambda r: r.name.lower()
    D = [f"\tlocalparam\tREG_AW = {aw};\t// word address bits decoded", ""]
    if rw:
        D.append("\treg\t[31:0]\t" + ", ".join(f"r_{n(r)}" for r in rw) + ";\t// RW fields")
        D.append("\twire\t[31:0]\t" + ", ".join(f"wskd_r_{n(r)}" for r in rw) + ";")
    if pulse:
        D.append("\treg\t[31:0]\t" + ", ".join(f"p_{n(r)}" for r in pulse) + ";\t// PULSE fields")
    if w1c:
        D.append("\treg\t[31:0]\t" + ", ".join(f"f_{n(r)}" for r in w1c) + ";\t// W1C flags")
        D.append("\twire\t[31:0]\t" + ", ".join(f"w1c_set_{n(r)}" for r in w1c) + ";")
    if stored:
        D.append("\treg\t[31:0]\t" + ", ".join(f"s_{n(r)}" for r in stored) + ";\t// W1S / W1T / RS fields")
        D.append("\twire\t[31:0]\t" + ", ".join(f"s_next_{n(r)}" for r in stored) + ";")
    if sticky:
        D.append("\treg\t[31:0]\t" + ", ".join(f"k_{n(r)}" for r in sticky) + ";\t// W0C / RC flags")
        D.append("\twire\t[31:0]\t" + ", ".join(f"k_set_{n(r)}" for r in sticky) + ";")

    wsel = lambda r: f"(axil_write_ready && {sel('awskd_addr')} == {idx(r)})"
    rsel = lambda r: f"(axil_read_ready && {sel('arskd_addr')} == {idx(r)})"
    strobed = "apply_wstrb(0, wskd_data, wskd_strb)"

    def write_expr(x, mrw=0, m1s=0, m1c=0, m1t=0):
        """x after a write: value with byte strobes on mrw, set / clear / invert where 1 is written."""
        e = x
        if mrw:
            e = f"((apply_wstrb({x}, wskd_data, wskd_strb) & {_hex(32, mrw)}) | ({x} & ~{_hex(32, mrw)}))"
        if m1s:
            e = f"({e} | ({strobed} & {_hex(32, m1s)}))"
        if m1c:
            e = f"({e} & ~({strobed} & {_hex(32, m1c)}))"
        if m1t:
            e = f"({e} ^ ({strobed} & {_hex(32, m1t)}))"
        return e

    def alias_expr(x, al, mask):
        """x after a write through alias register al, on the primary's bits in mask."""
        return write_expr(x, al.alias_mask("RW") & mask, al.alias_mask("W1S") & mask,
                          al.alias_mask("W1C") & mask, al.alias_mask("W1T") & mask)

    def alias_writes(prim, mask):
        return [al for al in aliases if spec.primary(al) is prim and al.alias_mask("RW", "W1S", "W1C", "W1T") & mask]

    def hw_fields(r, kinds):
        return [f for f in sorted(r.fields, key=lambda f: f.lsb)
                if f.kind in kinds and (f.hwset or f.hwclr or f.we) and not r.alias]

    def hw_expr(r, x, kinds):
        """x after the IP's writes (we > hwset > hwclr) of the fields of r in kinds."""
        e = x
        for f in hw_fields(r, kinds):
            b, m = fbase(r, f), _hex(32, f.mask)
            v = x
            if f.hwclr:
                v = f"(i_{b}_hwclr ? 32'h0 : {v})"
            if f.hwset:
                v = f"(i_{b}_hwset ? {m} : {v})"
            if f.we:
                v = f"(i_{b}_we ? {_concat_kind(r, {f.name: f'i_{b}'})} : {v})"
            e = f"(({e} & ~{m}) | ({v} & {m}))"
        return e

    def alias_hw_expr(x, al, mask, r, kinds):
        """A write through alias al: the alias action on the fields it writes, the IP's writes on the others."""
        if not hw_fields(r, kinds):
            return alias_expr(x, al, mask)
        wm = _hex(32, al.alias_mask("RW", "W1S", "W1C", "W1T") & mask)
        return f"(({alias_expr(x, al, mask)} & {wm}) | ({hw_expr(r, x, kinds)} & ~{wm}))"

    rw_hw = [r for r in rw if hw_fields(r, ("RW",))]
    rw_plain = [r for r in rw if r not in rw_hw]
    if rw_hw:
        D.append("\twire\t[31:0]\t" + ", ".join(f"r_next_{n(r)}" for r in rw_hw) + ";")
    exts = spec.externals
    regs = [r for r in regs if not r.external]
    if exts or spec.has_err:
        D += [""] + _ext_declarations(spec, exts, sel, idx)
        t = _ext_handshake(t, spec, exts)
    t = _template_replace(t, "\treg\t[31:0]\tr0, r1, r2, r3;\n\twire\t[31:0]\twskd_r0, wskd_r1, wskd_r2, wskd_r3;\n",
                          "\n".join(D) + "\n", "r0..r3 declarations")

    # ---------------------------------------------------------------- register logic
    read_val, irq_terms, irq_flags, L = {}, [], [], []
    a = L.append

    def cur(r, f):
        """Value of 1-bit field f of register r (a swwe / swwel enable)."""
        b = fbase(r, f)
        if f.kind == "RW":
            return f"r_{n(r)}[{f.lsb}]"
        if f.kind in STORED_KINDS:
            return f"s_{n(r)}[{f.lsb}]"
        return f"s2_{b}" if f.sync else f"i_{b}"

    def sw_en(r, f):
        """Expression that is 1 while the bus may write field f (None: always)."""
        ref = f.swwe or f.swwel
        if not ref:
            return None
        if ref == "true":
            e = f"i_{fbase(r, f)}_{'swwe' if f.swwe else 'swwel'}"
        else:
            e = cur(*spec.ref_field(r, ref))
        return e if f.swwe else f"!{e}"

    gated = [r for r in regs if any(f.swwe or f.swwel for f in r.fields)]

    def g(r, new, old):
        """new where the bus may write, old on the bits of fields whose write is blocked."""
        return new if r not in gated else f"(({new} & ~swb_{n(r)}) | ({old} & swb_{n(r)}))"

    def gm(r):
        return f" & ~swb_{n(r)}" if r in gated else ""

    if gated:
        a("\t// Bus write enables (SystemRDL swwe / swwel): swb_<reg> is 1 on the bits of the fields whose")
        a("\t// bus write is blocked now; those bits keep their value (or take the IP's write)")
        for r in gated:
            src = {}
            for f in r.fields:
                if f.swwe or f.swwel:
                    e = sw_en(r, f)
                    blk = e[1:] if f.swwel else f"!{e}"      # 1 while the write is blocked
                    src[f.name] = f"({blk})" if f.width == 1 else f"{{{f.width}{{{blk}}}}}"
            a(f"\twire\t[31:0]\tswb_{n(r)} = " + _concat_kind(r, src) + ";")
        a("")
    if rw:
        a("\t// RW fields: one word per register, written with apply_wstrb()")
        a("\t// apply_wstrb(old_data, new_data, write_strobes)")
        for r in rw:
            a(f"\tassign\twskd_r_{n(r)} = apply_wstrb(r_{n(r)}, wskd_data, wskd_strb);")
        a("")
        for r in rw:
            a(f"\tinitial\tr_{n(r)} = {_hex(32, r.reset_value & r.mask_of('RW'))};")
        if rw_plain:
            a("\talways @(posedge S_AXI_ACLK)")
            a("\tif (i_reset)")
            a("\tbegin")
            for r in rw_plain:
                a(f"\t\tr_{n(r)} <= {_hex(32, r.reset_value & r.mask_of('RW'))};")
            a("\tend else if (axil_write_ready)")
            a("\tbegin")
            a(f"\t\tcase({sel('awskd_addr')})")
            for r in rw_plain:
                a(f"\t\t{idx(r)}:\tr_{n(r)} <= {g(r, f'wskd_r_{n(r)}', f'r_{n(r)}')} & {_hex(32, r.mask_of('RW'))};")
            for r in rw_plain:
                m = r.mask_of("RW")
                for al in alias_writes(r, m):
                    a(f"\t\t{idx(al)}:\tr_{n(r)} <= {g(r, alias_expr(f'r_{n(r)}', al, m), f'r_{n(r)}')} & {_hex(32, m)};\t// alias {al.name}")
            a("\t\tendcase")
            a("\tend")
        a("")
    if rw_hw:
        a("\t// RW registers with fields the IP also writes (we > hwset > hwclr); in the same clock the")
        a("\t// bus wins (SystemRDL precedence = sw): a write of the register replaces the IP's writes")
        for r in rw_hw:
            m = r.mask_of("RW")
            x = f"r_{n(r)}"
            e = f"\t\t{wsel(r)} ? {g(r, f'wskd_r_{n(r)}', hw_expr(r, x, ('RW',)))}"
            for al in alias_writes(r, m):
                e += f"\n\t\t: {wsel(al)} ? {g(r, alias_hw_expr(x, al, m, r, ('RW',)), hw_expr(r, x, ('RW',)))}"
            a(f"\tassign\tr_next_{n(r)} =")
            a(e + f"\n\t\t: {hw_expr(r, x, ('RW',))};")
        for r in rw_hw:
            a("\talways @(posedge S_AXI_ACLK)")
            a("\tif (i_reset)")
            a(f"\t\tr_{n(r)} <= {_hex(32, r.reset_value & r.mask_of('RW'))};")
            a("\telse")
            a(f"\t\tr_{n(r)} <= r_next_{n(r)} & {_hex(32, r.mask_of('RW'))};")
        a("")
    if pulse:
        a("\t// PULSE fields: a 1 written gives a pulse of one clock")
        for r in pulse:
            a(f"\tinitial\tp_{n(r)} = 0;")
        a("\talways @(posedge S_AXI_ACLK)")
        a("\tif (i_reset)")
        a("\tbegin")
        for r in pulse:
            a(f"\t\tp_{n(r)} <= 0;")
        a("\tend else begin")
        for r in pulse:
            a(f"\t\tp_{n(r)} <= 0;")
        a("\t\tif (axil_write_ready)")
        a(f"\t\tcase({sel('awskd_addr')})")
        for r in pulse:
            a(f"\t\t{idx(r)}:\tp_{n(r)} <= apply_wstrb(0, wskd_data, wskd_strb) & {_hex(32, r.mask_of('PULSE'))};")
        a("\t\tendcase")
        a("\tend")
        a("")
    edges = [(r, f) for r in regs for f in r.fields if f.kind in FLAG_KINDS and f.intr_type and not r.alias]
    if edges:
        a("\t// Flag inputs that set at an edge (SystemRDL posedge / negedge / bothedge intr): previous value")
        for r, f in edges:
            b = fbase(r, f)
            a(f"\treg\t{_vw(f.width).strip()}\te_{b};")
            a(f"\tinitial\te_{b} = 0;")
            a("\talways @(posedge S_AXI_ACLK)")
            a("\tif (i_reset)")
            a(f"\t\te_{b} <= 0;")
            a("\telse")
            a(f"\t\te_{b} <= i_{b};")
        a("")

    def flag_src(r, f):
        b = fbase(r, f)
        return {"": f"i_{b}", "posedge": f"(i_{b} & ~e_{b})", "negedge": f"(~i_{b} & e_{b})",
                "bothedge": f"(i_{b} ^ e_{b})"}[f.intr_type]

    if w1c:
        a("\t// W1C flags: set by the IP input, cleared by writing 1 (set wins)")
        for r in w1c:
            src = {f.name: flag_src(r, f) for f in r.fields if f.kind == "W1C"}
            a(f"\tassign\tw1c_set_{n(r)} = " + _concat_kind(r, src) + ";")
        for r in w1c:
            a(f"\tinitial\tf_{n(r)} = 0;")
        for r in w1c:
            a("\talways @(posedge S_AXI_ACLK)")
            a("\tif (i_reset)")
            a(f"\t\tf_{n(r)} <= 0;")
            a(f"\telse if (axil_write_ready && {sel('awskd_addr')} == {idx(r)})")
            a(f"\t\tf_{n(r)} <= (f_{n(r)} & ~(apply_wstrb(0, wskd_data, wskd_strb) & {_hex(32, r.mask_of('W1C'))}{gm(r)}))")
            a(f"\t\t\t\t| w1c_set_{n(r)};")
            a("\telse")
            a(f"\t\tf_{n(r)} <= f_{n(r)} | w1c_set_{n(r)};")
            a("")
    if stored:
        a("\t// W1S / W1T / RS fields: written by the bus (RS: value with byte strobes, W1S / W1T: set /")
        a("\t// invert where 1 is written), also through alias registers; RS: set to all ones by a read")
        a("\t// (in the same clock as a write, the read wins)")
        for r in stored:
            m = r.mask_of(*STORED_KINDS)
            x = f"s_{n(r)}"
            e = f"\t\t{wsel(r)} ? {g(r, write_expr(x, r.mask_of('RS'), r.mask_of('W1S'), 0, r.mask_of('W1T')), hw_expr(r, x, STORED_KINDS))}"
            for al in alias_writes(r, m):
                e += f"\n\t\t: {wsel(al)} ? {g(r, alias_hw_expr(x, al, m, r, STORED_KINDS), hw_expr(r, x, STORED_KINDS))}"
            a(f"\tassign\ts_next_{n(r)} =")
            a(e + f"\n\t\t: {hw_expr(r, x, STORED_KINDS)};")
        for r in stored:
            a(f"\tinitial\ts_{n(r)} = {_hex(32, r.reset_value & r.mask_of(*STORED_KINDS))};")
        for r in stored:
            m = r.mask_of(*STORED_KINDS)
            a("\talways @(posedge S_AXI_ACLK)")
            a("\tif (i_reset)")
            a(f"\t\ts_{n(r)} <= {_hex(32, r.reset_value & m)};")
            if r.mask_of("RS"):
                a(f"\telse if {rsel(r)}")
                a(f"\t\ts_{n(r)} <= (s_next_{n(r)} | {_hex(32, r.mask_of('RS'))}) & {_hex(32, m)};")
            a("\telse")
            a(f"\t\ts_{n(r)} <= s_next_{n(r)} & {_hex(32, m)};")
            a("")
    if sticky:
        a("\t// W0C / RC flags: set by the IP input, cleared by writing 0 (W0C, written bytes only) or by")
        a("\t// reading the register (RC); set wins")
        for r in sticky:
            src = {f.name: flag_src(r, f) for f in r.fields if f.kind in STICKY_KINDS}
            a(f"\tassign\tk_set_{n(r)} = " + _concat_kind(r, src) + ";")
        for r in sticky:
            a(f"\tinitial\tk_{n(r)} = 0;")
        for r in sticky:
            clr = []
            if r.mask_of("W0C"):
                clr.append(f"({wsel(r)} ? (apply_wstrb(0, ~wskd_data, wskd_strb) & {_hex(32, r.mask_of('W0C'))}{gm(r)}) : 32'h0)")
            if r.mask_of("RC"):
                clr.append(f"({rsel(r)} ? {_hex(32, r.mask_of('RC'))} : 32'h0)")
            a("\talways @(posedge S_AXI_ACLK)")
            a("\tif (i_reset)")
            a(f"\t\tk_{n(r)} <= 0;")
            a("\telse")
            a(f"\t\tk_{n(r)} <= (k_{n(r)} & ~({' | '.join(clr)})) | k_set_{n(r)};")
            a("")
    counters = [(r, f) for r in regs if not r.alias for f in sorted(r.fields, key=lambda f: f.lsb) if f.counter]
    if counters:
        a("\t// Counters (SystemRDL counter): + incrvalue on i_<f>_incr, - decrvalue on i_<f>_decr (both in one")
        a("\t// clock: the difference); the bus has precedence: a write of the register (RW) or a read")
        a("\t// (RC, rclr) in the same clock replaces the count. c_sum: the count with two more bits, its")
        a("\t// top bit set below 0 (underflow), the next one above the largest value (overflow)")
        for r, f in counters:
            b, w, top = fbase(r, f), f.width, (1 << f.width) - 1
            expr = f"{{ 2'b00, c_{b} }}"
            if f.counts_up:
                expr += f" + (i_{b}_incr ? {w + 2}'d{f.incr_step} : {w + 2}'d0)"
            if f.counts_down:
                expr += f" - (i_{b}_decr ? {w + 2}'d{f.decrvalue} : {w + 2}'d0)"
            sw = wsel(r) if f.kind == "RW" else rsel(r)
            a(f"\treg\t[{w - 1}:0]\tc_{b};")
            a(f"\twire\t[{w + 1}:0]\tc_sum_{b} = {expr};")
            if f.kind == "RW":
                a(f"\twire\t[31:0]\tc_wr_{b} = apply_wstrb({_concat_kind(r, {f.name: f'c_{b}'})}, wskd_data, wskd_strb);")
            a(f"\tinitial\tc_{b} = {_hex(w, f.reset)};")
            a("\talways @(posedge S_AXI_ACLK)")
            a("\tif (i_reset)")
            a(f"\t\tc_{b} <= {_hex(w, f.reset)};")
            a(f"\telse if {sw}")
            a(f"\t\tc_{b} <= " + (f"c_wr_{b}[{f.msb}:{f.lsb}];" if f.kind == "RW" else f"{w}'d0;"))
            if f.counts_down and f.decrsaturate:      # else: wrap (the low bits)
                a(f"\telse if (c_sum_{b}[{w + 1}])")
                a(f"\t\tc_{b} <= " + (f"{w}'d0;" if f.decrsaturate else f"c_sum_{b}[{w - 1}:0];"))
            if f.counts_up and f.incrsaturate:
                a(f"\telse if (c_sum_{b}[{w}])")
                a(f"\t\tc_{b} <= " + (f"{_hex(w, top)};" if f.incrsaturate else f"c_sum_{b}[{w - 1}:0];"))
            a("\telse")
            a(f"\t\tc_{b} <= c_sum_{b}[{w - 1}:0];")
            for k, cond in (("overflow", f"!c_sum_{b}[{w + 1}] && c_sum_{b}[{w}]"), ("underflow", f"c_sum_{b}[{w + 1}]")):
                if getattr(f, k):
                    a(f"\treg\tstb_{b}_{k};")
                    a(f"\tinitial\tstb_{b}_{k} = 0;")
                    a("\talways @(posedge S_AXI_ACLK)")
                    a("\tif (i_reset)")
                    a(f"\t\tstb_{b}_{k} <= 0;")
                    a("\telse")
                    a(f"\t\tstb_{b}_{k} <= !{sw} && {cond};")
                    a(f"\tassign\to_{b}_{k} = stb_{b}_{k};")
            if f.incrthreshold is not None:
                a(f"\tassign\to_{b}_incrthreshold = (c_{b} >= {_hex(w, f.incrthreshold)});")
            if f.decrthreshold is not None:
                a(f"\tassign\to_{b}_decrthreshold = (c_{b} <= {_hex(w, f.decrthreshold)});")
            a("")
    def trig(r, which):
        """Buffer trigger of r ("w" / "r"): None for the register itself, else its expression."""
        t = getattr(r, which + "buffer_trigger")
        if not t:
            return None
        if t == "true":
            return f"i_{n(r)}_{which}buffer_trigger"
        tg = spec.trigger_reg(r, t)
        if tg is not None:
            return (f"(axil_write_ready && {sel('awskd_addr')} == {idx(tg, tg.words - 1)})" if which == "w"
                    else f"(axil_read_ready && {sel('arskd_addr')} == {idx(tg)})")
        fr, ff = spec.ref_field(r, t)
        return f"p_{n(fr)}[{ff.lsb}]" if ff.kind == "PULSE" else cur(fr, ff)

    triggered = [r for r in wide if r.wbuffer_trigger or r.rbuffer_trigger]
    for r in wide:                      # a triggered one after the signals of its trigger (below)
        if r not in triggered:
            _wide_logic(a, r, idx, sel, read_val)
    syncs = [(r, f) for r in regs for f in r.fields if f.kind == "RO" and f.sync]
    if syncs:
        a("\t// RO inputs with a 2-FF synchronizer")
        for r, f in syncs:
            b = fbase(r, f)
            a(f"\treg\t{_vw(f.width).strip()}\ts1_{b}, s2_{b};")
            a(f"\tinitial\t{{ s2_{b}, s1_{b} }} = 0;")
            a("\talways @(posedge S_AXI_ACLK)")
            a(f"\t\t{{ s2_{b}, s1_{b} }} <= {{ s1_{b}, i_{b} }};")
        a("")
    strobes = [(r, k) for r in regs for k, on in (("wr", r.wr_strobe), ("rd", r.rd_strobe)) if on]
    if strobes:
        a("\t// Access strobes: one clock, the clock after the bus access")
        for r, k in strobes:
            a(f"\treg\tstb_{n(r)}_{k};")
            a(f"\tinitial\tstb_{n(r)}_{k} = 0;")
            a("\talways @(posedge S_AXI_ACLK)")
            a("\tif (i_reset)")
            a(f"\t\tstb_{n(r)}_{k} <= 0;")
            a("\telse")
            if k == "wr":
                a(f"\t\tstb_{n(r)}_{k} <= axil_write_ready && ({sel('awskd_addr')} == {idx(r)});")
            else:
                a(f"\t\tstb_{n(r)}_{k} <= axil_read_ready && ({sel('arskd_addr')} == {idx(r)});")
            a(f"\tassign\to_{n(r)}_{k} = stb_{n(r)}_{k};")
        a("")

    def lanes(f):
        lo, hi = f.lsb // 8, f.msb // 8
        return f"wskd_strb[{lo}]" if lo == hi else f"(|wskd_strb[{hi}:{lo}])"

    def field_access(r, f, k):
        """Condition of a swmod / swacc strobe: a write of the field (its register or an alias writing
        it, a byte of the field strobed), a read changing it (swmod) or any read (swacc)."""
        c = []
        en = f" && {sw_en(r, f)}" if sw_en(r, f) else ""     # a blocked write is no write
        if f.kind not in ("RO", "RC"):      # a write of a field the bus can write
            c.append(f"({wsel(r)} && {lanes(f)}{en})")
        for al in aliases:
            if spec.primary(al) is r:
                af = next((x for x in al.fields if x.name.upper() == f.name.upper()), None)
                if af is not None and af.kind != "RO":
                    c.append(f"({wsel(al)} && {lanes(f)}{en})")
        if k == "swacc" or f.kind in READ_SIDE_EFFECT_KINDS:
            c.append(rsel(r))
        if k == "swacc":
            for al in aliases:
                if spec.primary(al) is r and any(g.name.upper() == f.name.upper() for g in al.fields):
                    c.append(rsel(al))
        return " || ".join(c)

    fstrobes = [(r, f, k) for r in regs if not r.alias for f in sorted(r.fields, key=lambda f: f.lsb)
                for k, on in (("swmod", f.swmod), ("swacc", f.swacc)) if on]
    if fstrobes:
        a("\t// Field strobes (SystemRDL swmod: written, or changed by a read; swacc: read or written): one")
        a("\t// clock, the clock after the bus access, when the field already has its new value")
        for r, f, k in fstrobes:
            b = fbase(r, f)
            a(f"\treg\tstb_{b}_{k};")
            a(f"\tinitial\tstb_{b}_{k} = 0;")
            a("\talways @(posedge S_AXI_ACLK)")
            a("\tif (i_reset)")
            a(f"\t\tstb_{b}_{k} <= 0;")
            a("\telse")
            a(f"\t\tstb_{b}_{k} <= {field_access(r, f, k)};")
            a(f"\tassign\to_{b}_{k} = stb_{b}_{k};")
        a("")
    outs = []
    for r in regs:
        if r.alias:
            continue
        for f in sorted(r.fields, key=lambda f: f.lsb):
            b, sl = fbase(r, f), (f"[{f.msb}:{f.lsb}]" if f.width > 1 else f"[{f.lsb}]")
            if f.counter:
                outs.append(f"\tassign\to_{b} = c_{b};")
                read_val[(r.name, f.name)] = f"c_{b}"
            elif f.kind in STORED_KINDS:
                outs.append(f"\tassign\to_{b} = s_{n(r)}{sl};")
                read_val[(r.name, f.name)] = f"s_{n(r)}{sl}"
            elif f.kind in STICKY_KINDS:
                read_val[(r.name, f.name)] = f"k_{n(r)}{sl}"
                if f.irq:
                    irq_flags.append((r, f, f"k_{n(r)}{sl}"))
            elif f.kind == "RW":
                outs.append(f"\tassign\to_{b} = r_{n(r)}{sl};")
                read_val[(r.name, f.name)] = f"r_{n(r)}{sl}"
            elif f.kind == "PULSE":
                outs.append(f"\tassign\to_{b} = p_{n(r)}{sl};")
                read_val[(r.name, f.name)] = None
            elif f.kind == "W1C":
                read_val[(r.name, f.name)] = f"f_{n(r)}{sl}"
                if f.irq:
                    irq_flags.append((r, f, f"f_{n(r)}{sl}"))
            elif f.kind == "RO":
                read_val[(r.name, f.name)] = f"s2_{b}" if f.sync else f"i_{b}"
            elif f.kind == "CONST":
                read_val[(r.name, f.name)] = _hex(f.width, f.reset)
            if f.kind in FLAG_KINDS and f.hw == "rw":
                outs.append(f"\tassign\to_{b} = {read_val[(r.name, f.name)]};")
    for r, f, v in irq_flags:          # enable / mask: another field gates the flag's interrupt
        hit = spec.ref_field(r, f.irq_enable or f.irq_mask) if (f.irq_enable or f.irq_mask) else None
        if hit is None:
            irq_terms.append(f"(|{v})")
        else:
            g = read_val[(hit[0].name, hit[1].name)]
            irq_terms.append(f"(|({v} & {g}))" if f.irq_enable else f"(|({v} & ~{g}))")
    for al in aliases:                 # an alias reads the primary's fields
        prim = spec.primary(al)
        for f in al.fields:
            pf = next(p for p in prim.fields if p.name.upper() == f.name.upper())
            read_val[(al.name, f.name)] = read_val[(prim.name, pf.name)]
    for r in triggered:
        _wide_logic(a, r, idx, sel, read_val, trig(r, "w"), trig(r, "r"))
    if outs:
        a("\t// IP-side outputs")
        L.extend(outs)
        a("")
    if irq_terms:
        a("\t// Interrupt: any W1C flag marked irq is set")
        a("\tassign\to_irq = " + " | ".join(irq_terms) + ";")
        a("")
    a("\tinitial\taxil_read_data = 0;")
    a("\talways @(posedge S_AXI_ACLK)")
    a("\tif (OPT_LOWPOWER && !S_AXI_ARESETN)")
    a("\t\taxil_read_data <= 0;")
    a("\telse if (!S_AXI_RVALID || S_AXI_RREADY)")
    a("\tbegin")
    a(f"\t\tcase({sel('arskd_addr')})")
    for r in spec.regs:
        if r.external:
            if not r.mementries:            # a memory window: default (0), its data with its rd_ack
                a(f"\t\t{idx(r)}:\taxil_read_data\t<= 0;\t// external: i_{r.name.lower()}_rd_data with its rd_ack (below)")
            continue
        if not r.wordwise:
            a(f"\t\t{idx(r)}:\taxil_read_data\t<= {_concat(r, read_val)};")
            continue
        for k in range(r.words):
            v = f"rb_{r.name.lower()}[{32 * k + 31}:{32 * k}]" if r.buffer_reads and r.rbuffer_trigger else \
                f"rb_{r.name.lower()}[{32 * k - 1}:{32 * k - 32}]" if r.buffer_reads and k else \
                f"v_{r.name.lower()}[{32 * k + 31}:{32 * k}]"
            a(f"\t\t{idx(r, k)}:\taxil_read_data\t<= {v};")
    a("\t\tdefault:\taxil_read_data\t<= 0;")
    a("\t\tendcase")
    a("")
    a("\t\tif (OPT_LOWPOWER && !axil_read_ready)")
    a("\t\t\taxil_read_data <= 0;")
    for r in exts:
        a(f"\t\tif (ext_rack_{r.name.lower()})")
        a(f"\t\t\taxil_read_data <= i_{r.name.lower()}_rd_data & {_hex(32, r.mask_of('RW', 'RO'))};")
    a("\tend")
    if exts or spec.has_err:
        _ext_logic(a, spec, exts, sel, idx)
    a("")
    before, after = _template_cut(t, "\t// apply_wstrb(old_data, new_data, write_strobes)\n",
                                  "\tfunction [C_AXI_DATA_WIDTH-1:0]\tapply_wstrb;", "register logic")
    t = before + "\n".join(L) + "\n" + after

    # ---------------------------------------------------------------- formal: r0..r3 checks
    # the rest of the formal section (faxil_slave checks, cover) is kept
    before, after = _template_cut(t, "`define\tCHECK_REGISTERS\n", "\t// }}}\n\t////", "CHECK_REGISTERS")
    t = before + "\t// (easyaxil's faxil_register checks of r0..r3 do not apply to this register map)\n" \
        + _ext_formal(exts) + after
    return "\n".join(H) + "\n" + t


def _ext_declarations(spec, exts, sel, idx):
    """Declarations of the external-access and error-response logic (they come before the handshake)."""
    D = []
    if exts:
        D.append("\t// External registers (SystemRDL external): one access at a time, ended by the IP's ack")
        for r in exts:
            n = r.name.lower()
            D.append(f"\twire\text_rreq_{n} = axil_read_ready && {_hit(r, 'arskd_addr', spec.reg_aw)};")
            D.append(f"\twire\text_rack_{n} = i_{n}_rd_ack && (ext_rreq_{n} || ext_rp_{n});")
            if r.mask_of("RW"):
                D.append(f"\twire\text_wreq_{n} = axil_write_ready && {_hit(r, 'awskd_addr', spec.reg_aw)};")
                D.append(f"\twire\text_wack_{n} = i_{n}_wr_ack && (ext_wreq_{n} || ext_wp_{n});")
        D.insert(1, "\treg\t" + ", ".join(f"ext_rp_{r.name.lower()}" for r in exts) + ";\t// read waiting for rd_ack")
        w = [r for r in exts if r.mask_of("RW")]
        if w:
            D.insert(2, "\treg\t" + ", ".join(f"ext_wp_{r.name.lower()}" for r in w) + ";\t// write waiting for wr_ack")
        any_ = lambda pre, rs: " || ".join(f"{pre}_{r.name.lower()}" for r in rs) or "1'b0"
        D.append(f"\twire\text_rreq = {any_('ext_rreq', exts)}, ext_rack = {any_('ext_rack', exts)}, "
                 f"ext_rpend = {any_('ext_rp', exts)};")
        D.append(f"\twire\text_wreq = {any_('ext_wreq', w)}, ext_wack = {any_('ext_wack', w)}, "
                 f"ext_wpend = {any_('ext_wp', w)};")
        # an external write and an external read never start together (one request port per register);
        # when both wait they take turns
        D.append("\treg\text_rturn;\t// an external read goes first when both wait (set by an external write)")
        D.append("\twire\text_rwant;\t// a read waits and could start (but for external accesses)")
        D.append("\twire\text_waddr = " + (" || ".join(f"{_hit(r, 'awskd_addr', spec.reg_aw)}" for r in w) or "1'b0")
                 + ";\t// the write waiting is to an external register")
        D.append("\twire\text_raddr = " + " || ".join(f"{_hit(r, 'arskd_addr', spec.reg_aw)}" for r in exts)
                 + ";\t// the read waiting is of an external register")
    if spec.has_err:
        D.append("\treg\t[1:0]\taxil_bresp, axil_rresp;\t// SLVERR (err_if_bad_addr / err_if_bad_rw)")
    return D


def _hit(r, addr, aw):
    """Verilog: the word address addr (REG_AW bits used) is register r (a memory window: one of its
    entries)."""
    if not r.mementries:
        return f"{addr}[REG_AW-1:0] == {aw}'d{r.index}"
    k = r.mementries.bit_length() - 1
    return "1'b1" if k >= aw else f"{addr}[REG_AW-1:{k}] == {aw - k}'d{r.index >> k}"


EXT_WAIT = 1     # clocks an external access adds to the formal waiting bounds: its ack may come one clock late


def _ext_handshake(t, spec, exts):
    """easyaxil's handshake with external accesses (no new access while one waits for its ack; the
    response when the ack comes) and error responses."""
    if exts:
        # responses stay in order: no write while an external write waits, no read while an external
        # read waits; no external read while an external write starts or waits and no external write
        # while an external read waits; when both could start, ext_rturn says which one goes
        busy_r = "!ext_rpend && !(ext_raddr && (ext_wpend || ext_wreq))"
        t = _template_replace(t, "\t\tassign\taxil_write_ready = awskd_valid && wskd_valid\n"
                                 "\t\t\t\t&& (!S_AXI_BVALID || S_AXI_BREADY);",
                              "\t\tassign\taxil_write_ready = awskd_valid && wskd_valid\n"
                              "\t\t\t\t&& (!S_AXI_BVALID || S_AXI_BREADY)\n"
                              "\t\t\t\t&& !ext_wpend && !(ext_waddr && (ext_rpend\n"
                              "\t\t\t\t\t|| (ext_rturn && ext_rwant && ext_raddr)));",
                              "skid write ready")
        # AWREADY is registered: decided one clock early (a read starting now waits then)
        t = _template_replace(t, "\t\t\t\t&& (S_AXI_AWVALID && S_AXI_WVALID)\n"
                                 "\t\t\t\t&& (!S_AXI_BVALID || S_AXI_BREADY);",
                              "\t\t\t\t&& (S_AXI_AWVALID && S_AXI_WVALID)\n"
                              "\t\t\t\t&& (!S_AXI_BVALID || S_AXI_BREADY)\n"
                              "\t\t\t\t&& !ext_wpend && !(ext_waddr && (ext_rpend || ext_rreq\n"
                              "\t\t\t\t\t|| (ext_rturn && ext_rwant && ext_raddr)));",
                              "simple write ready")
        t = _template_replace(t, "\telse if (axil_write_ready)\n\t\taxil_bvalid <= 1;",
                              "\telse if ((axil_write_ready && !ext_wreq) || ext_wack)\n\t\taxil_bvalid <= 1;", "bvalid")
        t = _template_replace(t, "\t\tassign\taxil_read_ready = arskd_valid\n"
                                 "\t\t\t\t&& (!axil_read_valid || S_AXI_RREADY);",
                              "\t\tassign\taxil_read_ready = arskd_valid\n"
                              f"\t\t\t\t&& (!axil_read_valid || S_AXI_RREADY) && {busy_r};\n"
                              "\t\tassign\text_rwant = arskd_valid && (!axil_read_valid || S_AXI_RREADY);",
                              "skid read ready")
        # and, unless it is the reads' turn (ext_rturn), no external read in the clock that decides an
        # external write: a read starting then makes the write wait
        t = _template_replace(t, "\t\t\taxil_arready = !S_AXI_RVALID;",
                              f"\t\t\taxil_arready = !S_AXI_RVALID && {busy_r}\n"
                              "\t\t\t\t&& !(ext_raddr && !ext_rturn && S_AXI_AWVALID && S_AXI_WVALID && ext_waddr\n"
                              "\t\t\t\t\t&& !S_AXI_AWREADY && (!S_AXI_BVALID || S_AXI_BREADY) && !ext_wpend);\n"
                              "\t\tassign\text_rwant = S_AXI_ARVALID && !S_AXI_RVALID;",
                              "simple read ready")
        t = _template_replace(t, "\telse if (axil_read_ready)\n\t\taxil_read_valid <= 1'b1;",
                              "\telse if ((axil_read_ready && !ext_rreq) || ext_rack)\n\t\taxil_read_valid <= 1'b1;",
                              "rvalid")
        # an external access may wait for the ack one clock (formal assumption below): EXT_WAIT more
        # for ZipCPU's waiting bounds
        t = _template_replace(t, "\t\t.F_AXI_MAXWAIT(3),\n\t\t.F_AXI_MAXDELAY(3),",
                              f"\t\t.F_AXI_MAXWAIT({3 + EXT_WAIT}),\t// 3 in easyaxil.v; + {EXT_WAIT} for external accesses\n"
                              f"\t\t.F_AXI_MAXDELAY({3 + EXT_WAIT}),\t// 3 in easyaxil.v", "faxil_slave bounds")
        for old, new, cnt in (("(S_AXI_BVALID ? 1:0)", "((S_AXI_BVALID || ext_wpend) ? 1:0)", 3),
                              ("(S_AXI_RVALID ? 1:0)", "((S_AXI_RVALID || ext_rpend) ? 1:0)", 2)):
            if t.count(old) != cnt:
                raise SpecError(tr("easyaxil.v template: expected line not found: {0}").format("outstanding"))
            t = t.replace(old, new)
    if spec.has_err:
        t = _template_replace(t, "\tassign\tS_AXI_BRESP = 2'b00;", "\tassign\tS_AXI_BRESP = axil_bresp;", "BRESP")
        t = _template_replace(t, "\tassign\tS_AXI_RRESP = 2'b00;", "\tassign\tS_AXI_RRESP = axil_rresp;", "RRESP")
    return t


def _ext_logic(a, spec, exts, sel, idx):
    """The waiting flags of the external registers and the error responses."""
    if exts:
        a("\tinitial\text_rturn = 0;")
        a("\talways @(posedge S_AXI_ACLK)")
        a("\tif (i_reset)")
        a("\t\text_rturn <= 0;")
        a("\telse if (ext_wreq)")
        a("\t\text_rturn <= 1;")
        a("\telse if (ext_rreq)")
        a("\t\text_rturn <= 0;")
        a("")
    for r in exts:
        n = r.name.lower()
        for d, req, ack in (("r", f"ext_rreq_{n}", f"i_{n}_rd_ack"), ("w", f"ext_wreq_{n}", f"i_{n}_wr_ack")):
            if d == "w" and not r.mask_of("RW"):
                continue
            a(f"\tinitial\text_{d}p_{n} = 0;")
            a("\talways @(posedge S_AXI_ACLK)")
            a("\tif (i_reset)")
            a(f"\t\text_{d}p_{n} <= 0;")
            a(f"\telse if ({req} && !{ack})")
            a(f"\t\text_{d}p_{n} <= 1;")
            a(f"\telse if ({ack})")
            a(f"\t\text_{d}p_{n} <= 0;")
        wr = r.mask_of("RW")
        a(f"\tassign\to_{n}_req = ext_rreq_{n}" + (f" || ext_wreq_{n};" if wr else ";"))
        a(f"\tassign\to_{n}_req_is_wr = " + (f"ext_wreq_{n};" if wr else "1'b0;"))
        if r.mementries:
            k = r.mem_aw - 2
            rd_a = f"{{ arskd_addr[{k - 1}:0], 2'b00 }}"
            a(f"\tassign\to_{n}_addr = " + (f"ext_wreq_{n} ? {{ awskd_addr[{k - 1}:0], 2'b00 }} : {rd_a};"
                                           if wr else f"{rd_a};"))
        if wr:
            a(f"\tassign\to_{n}_wr_data = wskd_data;")
            a(f"\tassign\to_{n}_wr_biten = {{ " + ", ".join(f"{{8{{wskd_strb[{i}]}}}}" for i in (3, 2, 1, 0))
              + f" }} & {_hex(32, wr)};")
        a("")
    if not spec.has_err:
        return
    a("\t// Error responses: SLVERR for " + " and ".join(
        (["an unused offset (err_if_bad_addr)"] if spec.err_if_bad_addr else [])
        + (["a write of a register with nothing to write / a read of one with nothing to read (err_if_bad_rw)"]
           if spec.err_if_bad_rw else [])))
    bad = "2'b10" if spec.err_if_bad_addr else "2'b00"
    for d, addr, ready, ok in (("b", "awskd_addr", "axil_write_ready", "sw_writable"),
                               ("r", "arskd_addr", "axil_read_ready", "sw_readable")):
        a(f"\tinitial\taxil_{d}resp = 0;")
        a("\talways @(posedge S_AXI_ACLK)")
        a("\tif (i_reset)")
        a(f"\t\taxil_{d}resp <= 0;")
        a(f"\telse if ({ready})")
        mems = [r for r in spec.regs if r.mementries]
        for i, r in enumerate(mems):        # memory windows: every entry
            v = "2'b10" if spec.err_if_bad_rw and not getattr(r, ok) else "2'b00"
            a(f"\t{'if' if i == 0 else 'else if'} ({_hit(r, addr, spec.reg_aw)})\taxil_{d}resp <= {v};")
        if mems:
            a("\telse")
        a(f"\tcase({sel(addr)})")
        for r in spec.regs:
            if r.mementries:
                continue
            v = "2'b10" if spec.err_if_bad_rw and not getattr(r, ok) else "2'b00"
            for k in range(r.words):
                a(f"\t{idx(r, k)}:\taxil_{d}resp <= {v};")
        a(f"\tdefault:\taxil_{d}resp <= {bad};")
        a("\tendcase")
    a("")


def _ext_formal(exts):
    """Formal assumptions on the IP side of the external registers: an ack only for a request, and
    at the latest in the clock after it (easyaxil's faxil_slave waiting bounds)."""
    if not exts:
        return ""
    L = ["\t// External registers: an ack only answers a request, in its clock or the next one"]
    for r in exts:
        n = r.name.lower()
        L.append(f"\talways @(*) if (S_AXI_ARESETN) assume(!i_{n}_rd_ack || ext_rreq_{n} || ext_rp_{n});")
        L.append(f"\talways @(*) if (S_AXI_ARESETN && ext_rp_{n}) assume(i_{n}_rd_ack);")
        if r.mask_of("RW"):
            L.append(f"\talways @(*) if (S_AXI_ARESETN) assume(!i_{n}_wr_ack || ext_wreq_{n} || ext_wp_{n});")
            L.append(f"\talways @(*) if (S_AXI_ARESETN && ext_wp_{n}) assume(i_{n}_wr_ack);")
    return "\n".join(L) + "\n"


def _concat_kind(reg, src):
    """32-bit expression with src[field name] in the field's bits and zeros elsewhere."""
    parts, pos = [], 32
    for f in sorted((f for f in reg.fields if f.name in src), key=lambda f: -f.lsb):
        if f.msb + 1 < pos:
            parts.append(f"{pos - f.msb - 1}'h0")
        parts.append(src[f.name])
        pos = f.lsb
    if pos > 0:
        parts.append(f"{pos}'h0")
    return "{ " + ", ".join(parts) + " }"


def _wide_logic(a, r, idx, sel, read_val, wtrig=None, rtrig=None):
    """A SystemRDL wide register (regwidth > 32) or a buffered register: its storage, the write buffer
    (buffer_writes: the top word commits, or wtrig), the read buffer (buffer_reads: the lowest word
    latches the others, or rtrig latches every word) and its outputs; v_<reg> is its value over all
    words."""
    n, N, W = r.name.lower(), r.regwidth, r.words
    m, reset = r.mask_of("RW"), r.reset_value & r.mask_of("RW")
    words = f"0x{r.offset:02X} - 0x{r.offset + 4 * W - 4:02X}"
    wtxt = f"write buffer, committed by {r.wbuffer_trigger if r.wbuffer_trigger != 'true' else f'i_{n}_wbuffer_trigger'}" \
        if wtrig else "write buffer, a write of the top word commits the bytes written"
    rtxt = f"read buffer, latched by {r.rbuffer_trigger if r.rbuffer_trigger != 'true' else f'i_{n}_rbuffer_trigger'}" \
        if rtrig else "read buffer, a read of the lowest word latches the others"
    head = f"\t// Wide register {r.name} (SystemRDL regwidth = {N}, words {words}, lowest word first)" if W > 1 \
        else f"\t// Buffered register {r.name}"
    a(head + (": " + wtxt if r.buffer_writes else "")
      + (("; " if r.buffer_writes else ": ") + rtxt if r.buffer_reads else ""))
    wsel = lambda k: f"(axil_write_ready && {sel('awskd_addr')} == {idx(r, k)})"
    if m:
        a(f"\treg\t[{N - 1}:0]\tr_{n};")
        a(f"\tinitial\tr_{n} = {_hex(N, reset)};")
    if m and r.buffer_writes and wtrig:
        a(f"\treg\t[{N - 1}:0]\twb_{n};\t// written, waiting for the trigger")
        a(f"\treg\t[{N // 8 - 1}:0]\twbe_{n};\t// bytes written since the last commit")
        a(f"\twire\t[{N - 1}:0]\twbm_{n} = {{ " + ", ".join(f"{{8{{wbe_{n}[{i}]}}}}" for i in range(N // 8 - 1, -1, -1)) + " };")
        a(f"\tinitial\twb_{n} = 0;")
        a(f"\tinitial\twbe_{n} = 0;")
        a("\talways @(posedge S_AXI_ACLK)")
        a("\tif (i_reset)")
        a("\tbegin")
        a(f"\t\twb_{n} <= 0;")
        a(f"\t\twbe_{n} <= 0;")
        a("\tend else begin")
        a(f"\t\tif ({wtrig})")
        a(f"\t\t\twbe_{n} <= 0;")
        a("\t\tif (axil_write_ready)")
        a(f"\t\tcase({sel('awskd_addr')})")
        for k in range(W):
            lo = 32 * k
            a(f"\t\t{idx(r, k)}:\tbegin")
            a(f"\t\t\twb_{n}[{lo + 31}:{lo}] <= apply_wstrb(wb_{n}[{lo + 31}:{lo}], wskd_data, wskd_strb);")
            a(f"\t\t\twbe_{n}[{4 * k + 3}:{4 * k}] <= ({wtrig} ? 4'h0 : wbe_{n}[{4 * k + 3}:{4 * k}]) | wskd_strb;")
            a("\t\t\tend")
        a("\t\tendcase")
        a("\tend")
        a("\talways @(posedge S_AXI_ACLK)")
        a("\tif (i_reset)")
        a(f"\t\tr_{n} <= {_hex(N, reset)};")
        a(f"\telse if ({wtrig})")
        a(f"\t\tr_{n} <= ((wb_{n} & wbm_{n}) | (r_{n} & ~wbm_{n})) & {_hex(N, m)};")
    elif m and r.buffer_writes:
        hb = N - 32                                   # bits of the words below the top one
        a(f"\treg\t[{hb - 1}:0]\twb_{n};\t// words below the top one, written")
        a(f"\treg\t[{hb // 8 - 1}:0]\twbe_{n};\t// their bytes written since the last commit")
        a(f"\twire\t[{hb - 1}:0]\twbm_{n} = {{ " + ", ".join(f"{{8{{wbe_{n}[{i}]}}}}" for i in range(hb // 8 - 1, -1, -1)) + " };")
        a(f"\tinitial\twb_{n} = 0;")
        a(f"\tinitial\twbe_{n} = 0;")
        a("\talways @(posedge S_AXI_ACLK)")
        a("\tif (i_reset)")
        a("\tbegin")
        a(f"\t\twb_{n} <= 0;")
        a(f"\t\twbe_{n} <= 0;")
        a("\tend else if (axil_write_ready)")
        a(f"\tcase({sel('awskd_addr')})")
        for k in range(W - 1):
            lo = 32 * k
            a(f"\t{idx(r, k)}:\tbegin")
            a(f"\t\twb_{n}[{lo + 31}:{lo}] <= apply_wstrb(wb_{n}[{lo + 31}:{lo}], wskd_data, wskd_strb);")
            a(f"\t\twbe_{n}[{4 * k + 3}:{4 * k}] <= wbe_{n}[{4 * k + 3}:{4 * k}] | wskd_strb;")
            a("\t\tend")
        a(f"\t{idx(r, W - 1)}:\twbe_{n} <= 0;")
        a("\tendcase")
        a("\talways @(posedge S_AXI_ACLK)")
        a("\tif (i_reset)")
        a(f"\t\tr_{n} <= {_hex(N, reset)};")
        a(f"\telse if {wsel(W - 1)}")
        a(f"\t\tr_{n} <= {{ apply_wstrb(r_{n}[{N - 1}:{N - 32}], wskd_data, wskd_strb),")
        a(f"\t\t\t(wb_{n} & wbm_{n}) | (r_{n}[{hb - 1}:0] & ~wbm_{n}) }} & {_hex(N, m)};")
    elif m:
        a("\talways @(posedge S_AXI_ACLK)")
        a("\tif (i_reset)")
        a(f"\t\tr_{n} <= {_hex(N, reset)};")
        a("\telse if (axil_write_ready)")
        a(f"\tcase({sel('awskd_addr')})")
        for k in range(W):
            mk = (m >> (32 * k)) & 0xFFFFFFFF
            if mk:
                lo = 32 * k
                a(f"\t{idx(r, k)}:\tr_{n}[{lo + 31}:{lo}] <= apply_wstrb(r_{n}[{lo + 31}:{lo}], wskd_data, wskd_strb) & {_hex(32, mk)};")
        a("\tendcase")
    for f in r.fields:
        b = fbase(r, f)
        read_val[(r.name, f.name)] = {"RW": f"r_{n}{f.bits}", "RO": f"i_{b}", "CONST": _hex(f.width, f.reset)}[f.kind]
        if f.kind == "RW":
            a(f"\tassign\to_{b} = r_{n}{f.bits};")
    a(f"\twire\t[{N - 1}:0]\tv_{n} = {_concat(r, read_val, N)};")
    if r.buffer_reads and rtrig:
        a(f"\treg\t[{N - 1}:0]\trb_{n};\t// every word, latched by the trigger")
        a(f"\tinitial\trb_{n} = 0;")
        a("\talways @(posedge S_AXI_ACLK)")
        a("\tif (i_reset)")
        a(f"\t\trb_{n} <= 0;")
        a(f"\telse if ({rtrig})")
        a(f"\t\trb_{n} <= v_{n};")
    elif r.buffer_reads:
        a(f"\treg\t[{N - 33}:0]\trb_{n};\t// words above the lowest one, latched by its read")
        a(f"\tinitial\trb_{n} = 0;")
        a("\talways @(posedge S_AXI_ACLK)")
        a("\tif (i_reset)")
        a(f"\t\trb_{n} <= 0;")
        a(f"\telse if (axil_read_ready && {sel('arskd_addr')} == {idx(r)})")
        a(f"\t\trb_{n} <= v_{n}[{N - 1}:32];")
    a("")


def _concat(reg, read_val, width=32):
    """Read-back expression of width bits with zero filling between fields."""
    parts, pos = [], width
    # a PULSE field that shares its bits with an RO field reads as the RO field
    shared = [f for f in reg.fields if f.kind == "PULSE" and not reg.alias
              and any(g is not f and g.mask & f.mask for g in reg.fields)]
    for f in sorted((f for f in reg.fields if f not in shared), key=lambda f: -f.lsb):
        if f.msb + 1 < pos:
            parts.append(f"{pos - f.msb - 1}'h0")
        expr = read_val[(reg.name, f.name)]
        parts.append(expr if expr is not None else f"{f.width}'h0")
        pos = f.lsb
    if pos > 0:
        parts.append(f"{pos}'h0")
    return "{ " + ", ".join(parts) + " }"


def _user_ports(spec):
    """(direction, width, name, comment) for every IP-side port."""
    ports = []
    for r in spec.regs:
        for f in sorted(r.fields, key=lambda f: f.lsb):
            for p, w, extra in field_ports(r, f):
                d = "output" if p.startswith("o_") else "input"
                note = f" {extra}" if extra else \
                    (" (set pulse)" if not f.intr_type else f" ({f.intr_type} sets)") if f.kind in FLAG_KINDS else ""
                comment = f"{r.name}.{f.name} {f.kind}" + (f" sync" if f.sync else "") + note
                ports.append((d, w, p, comment))
        ports += reg_ports(r)
    if spec.has_irq():
        ports.append(("output", 1, "o_irq", "any enabled W1C flag"))
    return ports


# ============================================================================
# Instantiation templates
# ============================================================================
def gen_inst(spec: ModuleSpec):
    ports = _user_ports(spec)
    L = [f"// Instantiation template for {spec.module} (generated by axilgen.py)",
         f"{spec.module} #(", "    .C_AXI_ADDR_WIDTH (32)", f") u_{spec.module} ("]
    axi = ["S_AXI_ACLK", "S_AXI_ARESETN", "S_AXI_AWVALID", "S_AXI_AWREADY", "S_AXI_AWADDR",
           "S_AXI_AWPROT", "S_AXI_WVALID", "S_AXI_WREADY", "S_AXI_WDATA", "S_AXI_WSTRB",
           "S_AXI_BVALID", "S_AXI_BREADY", "S_AXI_BRESP", "S_AXI_ARVALID", "S_AXI_ARREADY",
           "S_AXI_ARADDR", "S_AXI_ARPROT", "S_AXI_RVALID", "S_AXI_RREADY", "S_AXI_RDATA",
           "S_AXI_RRESP"]
    names = axi + [p[2] for p in ports]
    for i, n in enumerate(names):
        L.append(f"    .{n:<24}({n}){',' if i < len(names) - 1 else ''}")
    L.append(");")
    return "\n".join(L) + "\n"


# ============================================================================
# Markdown
# ============================================================================
def _md(text):
    return str(text).strip().replace("|", "\\|").replace("\n", "<br>")


def gen_markdown(spec: ModuleSpec):
    L = [f"# {spec.module}", "", f"IP version: `{spec.version}`", "", spec.desc or "AXI4-Lite register wrapper.", "",
         "Addresses below are offsets from the slave base address set on the interconnect.  ",
         f"Decoded address bits: `[{spec.reg_aw + 1}:2]` (block repeats every 0x{spec.span:X} bytes)", ""]
    if spec.has_err:
        L += ["Error responses (SLVERR): " + "; ".join(
            (["an unused offset (err_if_bad_addr)"] if spec.err_if_bad_addr else [])
            + (["a write of a register with nothing to write, a read of one with nothing to read (err_if_bad_rw)"]
               if spec.err_if_bad_rw else [])) + ".", ""]
    L += ["## Registers", "", "| Offset | Register | Access | Reset | Description |", "|---|---|---|---|---|"]
    for r in spec.regs:
        reset = f"= {r.alias}" if r.alias else "IP" if r.external else f"0x{r.reset_value:0{r.regwidth // 4}X}"
        off = f"0x{r.offset:02X}" + (f" – 0x{r.offset + 4 * r.slots - 4:02X}" if r.slots > 1 else "")
        L.append(f"| {off} | {r.name} | {r.access} | {reset} | {_md(single_line(r.desc))} |")
    for r in spec.regs:
        L += ["", f"### 0x{r.offset:02X} {r.name}", "", r.desc or "", ""]
        if r.alias:
            L += [f"Alias of {r.alias}: reads its fields, a write acts on them as the kinds below say.", ""]
        if r.external:
            n = r.name.lower()
            L += [(f"Memory window (SystemRDL mem, {r.mementries} entries of 32 bits): the IP holds it; "
                   f"`o_{n}_addr` is the byte address of the entry. " if r.mementries else
                   "External register (SystemRDL external): the IP holds it. ")
                  + f"An access raises `o_{n}_req` for one clock (`o_{n}_req_is_wr` = 1: a write"
                  + (f", with `o_{n}_wr_data` and `o_{n}_wr_biten`" if r.mask_of("RW") else "")
                  + f"); the IP answers with `i_{n}_rd_ack` and `i_{n}_rd_data`"
                  + (f" / `i_{n}_wr_ack`" if r.mask_of("RW") else "")
                  + ", in that clock or later. One access at a time.", ""]
        if r.wordwise:
            words = ", ".join(f"0x{r.offset + 4 * k:02X} = [{32 * k + 31}:{32 * k}]" for k in range(r.words))

            def by(t, which):
                if t == "true":
                    return f"the input `i_{r.name.lower()}_{which}buffer_trigger`"
                if spec.trigger_reg(r, t) is not None:
                    tg = spec.trigger_reg(r, t)
                    return f"a write of {tg.name}" + (" (its top word)" if tg.words > 1 else "") if which == "w" \
                        else f"a read of {tg.name}" + (" (its lowest word)" if tg.words > 1 else "")
                return f"{t} = 1"
            wb = (f" Write buffer (buffer_writes, wbuffer_trigger = {r.wbuffer_trigger}): every write is held;"
                  f" {by(r.wbuffer_trigger, 'w')} commits the bytes written since the last commit (a write in"
                  " that clock waits for the next one)." if r.wbuffer_trigger else
                  " Write buffer (buffer_writes): the words below the top one are held; writing the top"
                  " word commits the whole register at once (the bytes written since the last commit).")
            rb = (f" Read buffer (buffer_reads, rbuffer_trigger = {r.rbuffer_trigger}): {by(r.rbuffer_trigger, 'r')}"
                  " latches the whole register; every word reads the latched value (0 after reset)."
                  if r.rbuffer_trigger else
                  " Read buffer (buffer_reads): reading the lowest word latches the others; read them after"
                  " it to get one consistent value.")
            L += [(f"Wide register (SystemRDL regwidth = {r.regwidth}), one 32-bit word per address: {words}."
                   if r.words > 1 else "Buffered register.")
                  + (wb if r.buffer_writes else "") + (rb if r.buffer_reads else ""), ""]
        L += ["| Bits | Field | Kind | Reset | Port | Description |", "|---|---|---|---|---|---|"]
        for f in sorted(r.fields, key=lambda f: -f.lsb):
            port = ", ".join(port_names(r, f)) or "—"
            kind = f.kind + (" (irq)" if f.irq else "") + (" (sync)" if f.sync else "")
            props = [k for k in ("hwset", "hwclr", "we", "swmod", "swacc") if getattr(f, k)]
            props += [f"hw = {f.hw}"] if f.hw else []
            props += [f.intr_type] if f.intr_type else []
            props += [f"enable = {f.irq_enable}"] if f.irq_enable else []
            props += [f"mask = {f.irq_mask}"] if f.irq_mask else []
            props += [k if getattr(f, k) == "true" else f"{k} = {getattr(f, k)}"
                      for k in ("swwe", "swwel") if getattr(f, k)]
            if f.counter:
                props += ["counter"] + ([f"incrvalue = {f.incr_step}"] if f.counts_up else []) + \
                    ([f"decrvalue = {f.decrvalue}"] if f.counts_down else []) + \
                    [k for k in COUNTER_FLAGS[1:] if getattr(f, k)] + \
                    [f"{k} = {getattr(f, k)}" for k in COUNTER_THRESHOLDS if getattr(f, k) is not None]
            if props:
                kind += " (" + ", ".join(props) + ")"
            reset = "—" if r.alias else "IP" if r.external else f"0x{f.reset:X}" if f.kind in ("RW", "CONST") + STORED_KINDS else "0"
            L.append(f"| {f.bits} | {f.name} | {kind} | {reset} | `{port}` | {_md(f.desc)} |")
        enum_fields = [f for f in sorted(r.fields, key=lambda f: -f.lsb) if f.values]
        for f in enum_fields:
            L += ["", f"**{f.name}** {f.bits} values:", "", "| Value | When read | When written |",
                  "|---|---|---|"]
            for e in sorted(f.values, key=lambda e: e.value):
                L.append(f"| 0x{e.value:X} | {_md(e.read) or '—'} | {_md(e.write) or '—'} |")
        strobes = [s for s, on in (("o_%s_wr" % r.name.lower(), r.wr_strobe),
                                   ("o_%s_rd" % r.name.lower(), r.rd_strobe)) if on]
        if strobes:
            L.append("")
            L.append("Strobes: " + ", ".join(f"`{s}`" for s in strobes))
    L += ["", "## Field kinds", ""] + [f"- **{k}**: {v}" for k, v in KIND_HELP.items()]
    return "\n".join(L) + "\n"


# ============================================================================
# Debug application project
# ============================================================================
def word_regs(spec: ModuleSpec):
    """The registers as the bus sees them, one per 32-bit word: a wide register (regwidth > 32) gives
    <REG>_0 (lowest address) ... <REG>_<n-1>; a field across words gives <FIELD>_<k> in word k, a
    field inside one word keeps its name. Narrow registers are returned as they are."""
    out = []
    for r in spec.regs:
        if r.words == 1:            # also a memory window: its first entry stands for it
            out.append(r)
            continue
        for k in range(r.words):
            lo, hi = 32 * k, 32 * k + 31
            fields = []
            for f in sorted(r.fields, key=lambda f: f.lsb):
                a, b = max(f.lsb, lo), min(f.msb, hi)
                if a > b:
                    continue
                whole = (a, b) == (f.lsb, f.msb)
                piece = ((f.reset >> (a - f.lsb)) & ((1 << (b - a + 1)) - 1))
                fields.append(FieldSpec(f.name if whole else f"{f.name}_{k}", a - lo, b - a + 1, f.kind, piece,
                                        f.desc if whole else f"{f.desc} [{b}:{a}] of {f.name}".strip(),
                                        values=list(f.values) if whole else [], fmt=f.fmt if whole else ""))
            note = f"word {k} of {r.regwidth} bits" + (", buffer_writes" if r.buffer_writes else "") + \
                (", buffer_reads" if r.buffer_reads else "")
            out.append(RegSpec(f"{r.name}_{k}", r.offset + 4 * k, f"{r.desc} ({note})" if r.desc else note,
                               fields=fields))
    return out


def to_ipblock(spec: ModuleSpec, base=0, with_spec=False):
    """IPBlock (model.py) of the register map, at `base` (a wide register as its 32-bit words,
    word_regs). with_spec: the IP also keeps the full spec (project IP definitions), so the HDL can
    be generated from it again."""
    from .model import Field, IPBlock, Register
    regs = []
    for r in word_regs(spec):
        fields = [Field(f.name, f.lsb, f.width, f.desc or KIND_HELP.get(f.kind, f.kind), kind=f.kind,
                        values=[EnumValue(e.value, e.read, e.write) for e in f.values], fmt=f.fmt)
                  for f in sorted(r.fields, key=lambda f: f.lsb)]
        regs.append(Register(r.name, r.offset, r.access, r.reset_value, r.desc, fields))
    return IPBlock(spec.module, base, spec.desc, regs, version=spec.version,
                   regspec=spec.to_dict() if with_spec else None, panel=spec.panel)


# register access -> field kind for register maps written without kinds (e.g. hand-made projects)
_ACCESS_KIND = {"RW": "RW", "RO": "RO", "WO": "PULSE"}


def spec_from_ipblock(ip):
    """ModuleSpec of an IP: its stored spec when it has one, otherwise built from the register map
    (fields without a kind take it from the register's access type). The module is the stored
    spec's own (an IP may name its slave differently, e.g. ARINC429 -> arinc429_axil), else the IP's
    name; renaming an IP renames both."""
    if getattr(ip, "regspec", None):
        from . import ipwrap as W
        if W.is_ip_definition(ip.regspec):
            spec, _names, _layout = W.elaborate_spec(ip.regspec, module=ip.name)
        else:
            spec = ModuleSpec.from_dict(ip.regspec)
            spec.module = ip.regspec.get("module") or ip.name
        spec.version = ip.version or spec.version
        spec.panel = spec.panel or getattr(ip, "panel", "")
        return spec
    regs = []
    for r in sorted(ip.registers, key=lambda r: r.offset):
        fields = []
        for f in r.fields:
            kind = f.kind or _ACCESS_KIND.get(r.access, "RW")
            reset = f.extract(r.reset) if kind in ("RW", "CONST") + STORED_KINDS else 0
            fields.append(FieldSpec(f.name, f.lsb, f.width, kind, reset, f.desc,
                                    values=[EnumValue(e.value, e.read, e.write) for e in f.values], fmt=f.fmt))
        if not fields:
            fields.append(FieldSpec(r.name, 0, 32, _ACCESS_KIND.get(r.access, "RW"), r.reset if r.access == "RW" else 0))
        regs.append(RegSpec(r.name, r.offset, r.desc, fields=fields))
    return ModuleSpec(ip.name, ip.desc, regs, True, ip.version or "1.0.0", panel=getattr(ip, "panel", ""))


def add_to_project(spec: ModuleSpec, path, replace=True, base=None):
    """Add (or replace) the IP definition in an existing .axproj.json, or create one. A new IP is
    also placed in the address map: at `base` (fixed) or, without it, at the next free address."""
    import os
    from . import addrmap
    from .model import IPInstance, Project
    if os.path.exists(path):
        proj = Project.load(path)
    else:
        proj = Project(os.path.basename(path).split(".")[0], [], path)
    ip = to_ipblock(spec, 0, with_spec=True)
    old = proj.get_ip(ip.name)
    if old and replace:
        proj.ips[proj.ips.index(old)] = ip
    elif old:
        raise SpecError(tr("The project already has an IP named '{0}'").format(ip.name))
    else:
        proj.ips.append(ip)
    if not proj.instances_of(ip.name) and not proj.get_instance(ip.name):
        if base is None:
            addrmap.add_instance(proj, ip.name)
        else:
            proj.instances.append(IPInstance(ip.name, ip.name, base, 0, True))
    else:
        try:
            addrmap.readdress(proj)
        except ValueError:
            pass
    proj.save(path)
    return proj


# ============================================================================
# Self-checking testbench
# ============================================================================
# the testbench's bus address: the IP decodes only its own offsets, so the upper bits are set to show
# that they are ignored (the IP's real address does not change the testbench)
TB_UPPER_BITS = 0xA5A5A000


def gen_testbench(spec: ModuleSpec, seed=1):
    """Self-checking testbench (only depends on the register spec)."""
    base = TB_UPPER_BITS
    rnd = random.Random(seed)
    # wide / buffered: _tb_wide; external: _tb_external
    m, regs = spec.module, [r for r in spec.regs if not r.wordwise and not r.external]
    exts = spec.externals
    ports = _user_ports(spec)
    ext_in = {n for r in exts for d, w, n, c in reg_ports(r) if d == "input"}   # driven by _tb_ext_model
    L = []
    a = L.append
    a("// Self-checking testbench for " + m + " (generated by axilgen.py)")
    a("// iverilog -g2012 -o tb " + m + "_tb.v " + m + ".v && vvp tb")
    a("`default_nettype none")
    a("module tb;")
    a("    reg clk = 0, rstn = 0;")
    a("    always #5 clk = ~clk;")
    a("    reg         awvalid = 0, wvalid = 0, bready = 0, arvalid = 0, rready = 0;")
    a("    reg  [31:0] awaddr = 0, araddr = 0, wdata = 0;")
    a("    reg  [3:0]  wstrb = 4'hF;")
    a("    wire        awready, wready, bvalid, arready, rvalid;")
    a("    wire [1:0]  bresp, rresp;")
    a("    wire [31:0] rdata;")
    for d, w, n, _ in ports:
        if d == "input" and n not in ext_in:
            a(f"    reg  {_vw(w)} {n} = 0;")
        else:
            a(f"    wire {_vw(w)} {n};")
    a("")
    xmem = {}               # model of the data of each external register's IP
    for r in exts:
        init = rnd.getrandbits(32)
        xmem[r.name] = _tb_mem_init(r, init)
        _tb_ext_model(a, r, init)
    if spec.has_err:
        a("    reg  [1:0]  last_bresp = 0, last_rresp = 0;")
        a("")
    a(f"    {m} #(.C_AXI_ADDR_WIDTH(32)) dut (")
    a("        .S_AXI_ACLK(clk), .S_AXI_ARESETN(rstn),")
    a("        .S_AXI_AWVALID(awvalid), .S_AXI_AWREADY(awready), .S_AXI_AWADDR(awaddr), .S_AXI_AWPROT(3'd0),")
    a("        .S_AXI_WVALID(wvalid), .S_AXI_WREADY(wready), .S_AXI_WDATA(wdata), .S_AXI_WSTRB(wstrb),")
    a("        .S_AXI_BVALID(bvalid), .S_AXI_BREADY(bready), .S_AXI_BRESP(bresp),")
    a("        .S_AXI_ARVALID(arvalid), .S_AXI_ARREADY(arready), .S_AXI_ARADDR(araddr), .S_AXI_ARPROT(3'd0),")
    a("        .S_AXI_RVALID(rvalid), .S_AXI_RREADY(rready), .S_AXI_RDATA(rdata), .S_AXI_RRESP(rresp)"
      + ("," if ports else ""))
    for i, (_, _, n, _) in enumerate(ports):
        a(f"        .{n}({n})" + ("," if i < len(ports) - 1 else ""))
    a("    );")
    a("")
    # pulse / strobe counters
    counters = [n for d, w, n, c in ports if d == "output" and (" PULSE" in c or c.endswith("strobe"))]
    for n in counters:
        a(f"    integer cnt_{n} = 0;")
        a(f"    reg  [31:0] last_{n} = 0;")
        a(f"    always @(posedge clk) if (|{n}) begin cnt_{n} = cnt_{n} + 1; last_{n} = {n}; end")
    a("")
    a("    integer errors = 0, checks = 0;")
    a("    task check(input [8*48-1:0] name, input [31:0] got, input [31:0] exp);")
    a("        begin")
    a("            checks = checks + 1;")
    a("            if (got !== exp) begin")
    a("                errors = errors + 1;")
    a("                $display(\"FAIL %0s: got %h expected %h\", name, got, exp);")
    a("            end")
    a("        end")
    a("    endtask")
    a("    task axi_write(input [31:0] adr, input [31:0] dat, input [3:0] stb);")
    a("        begin")
    a("            @(posedge clk); awaddr <= adr; wdata <= dat; wstrb <= stb;")
    a("            awvalid <= 1; wvalid <= 1; bready <= 1;")
    a("            @(posedge clk); while (!awready) @(posedge clk);")
    a("            awvalid <= 0; wvalid <= 0;")
    a("            while (!bvalid) @(posedge clk);")
    if spec.has_err:
        a("            last_bresp = bresp;")
    a("            @(posedge clk); bready <= 0;")
    a("        end")
    a("    endtask")
    a("    task axi_read(input [31:0] adr, output [31:0] dat);")
    a("        begin")
    a("            @(posedge clk); araddr <= adr; arvalid <= 1; rready <= 1;")
    a("            @(posedge clk); while (!arready) @(posedge clk);")
    a("            arvalid <= 0;")
    a("            while (!rvalid) @(posedge clk);")
    a("            dat = rdata;" + (" last_rresp = rresp;" if spec.has_err else "") + " @(posedge clk); rready <= 0;")
    a("        end")
    a("    endtask")
    a("")
    a("    reg [31:0] v;")
    a("    initial begin")
    a("        repeat (4) @(posedge clk); rstn <= 1; repeat (2) @(posedge clk);")
    a("")
    # full interconnect address: the IP must ignore the upper bits
    base_addr = base & ~(spec.span - 1) & 0xFFFFFFFF
    state = {}              # per-register model: values of the fields with storage (key: primary register)
    inputs = {}             # current value driven on each RO input
    swin = {}               # current value driven on each swwe / swwel input

    def target(r, f):
        """(register, field) holding the value of field f of register r (an alias: its primary's)."""
        if not r.alias:
            return r, f
        p = spec.primary(r)
        return p, next(g for g in p.fields if g.name.upper() == f.name.upper())

    def expect(r):
        v = 0
        for f in r.fields:
            t, tf = target(r, f)
            if (t.name, tf.name) in state:
                v |= (state[(t.name, tf.name)] << f.lsb) & f.mask
            elif tf.kind == "CONST":
                v |= (tf.reset << f.lsb) & f.mask
            elif tf.kind == "RO":
                v |= (inputs.get((t.name, tf.name), 0) << f.lsb) & f.mask
        return v

    def sw_allowed(r, f):
        """The bus may write field f of register r now (swwe / swwel, from the values before the write)."""
        ref = f.swwe or f.swwel
        if not ref:
            return True
        if ref == "true":
            v = swin.get(f"i_{fbase(r, f)}_{'swwe' if f.swwe else 'swwel'}", 0)
        else:
            er, ef = spec.ref_field(r, ref)
            v = state.get((er.name, ef.name), inputs.get((er.name, ef.name), 0))
        return bool(v) == bool(f.swwe)

    def written(r, data, strb):
        """Model of a bus write to r."""
        lanes = sum(0xFF << (8 * i) for i in range(4) if strb >> i & 1)
        allowed = {f.name: sw_allowed(*target(r, f)) for f in r.fields}
        for f in r.fields:
            t, tf = target(r, f)
            key = (t.name, tf.name)
            if key not in state or not allowed[f.name]:
                continue
            cur, m = state[key] << f.lsb, f.mask
            ones = data & lanes & m
            new = {"RW": (cur & ~(lanes & m)) | ones, "RS": (cur & ~(lanes & m)) | ones,
                   "W1S": cur | ones, "W1T": cur ^ ones, "W1C": cur & ~ones,
                   "W0C": cur & ~(~data & lanes & m)}.get(f.kind, cur)
            state[key] = (new & m) >> f.lsb

    def resp(r, d):
        """Expected BRESP (d = "b") / RRESP (d = "r") of an access to r (None: no error responses)."""
        if not spec.has_err:
            return None
        ok = r.sw_writable if d == "b" else r.sw_readable
        return 2 if spec.err_if_bad_rw and not ok else 0

    def rd(r, label, exp=None):
        """Read r and check it (expected: the model), then the read's side effects (RC, RS)."""
        a(f"        axi_read(32'h{base_addr + r.offset:08X}, v); check(\"{label}\", v, 32'h{expect(r) if exp is None else exp:08X});")
        if resp(r, "r") is not None:
            a(f"        check(\"{label} RRESP\", last_rresp, {resp(r, 'r')});")
        if not r.alias:
            for f in r.fields:
                if f.kind == "RC":
                    state[(r.name, f.name)] = 0
                elif f.kind == "RS":
                    state[(r.name, f.name)] = (1 << f.width) - 1

    def wr(r, data, strb="F"):
        a(f"        axi_write(32'h{base_addr + r.offset:08X}, 32'h{data:08X}, 4'h{strb});")
        if resp(r, "b") is not None:
            a(f"        check(\"{r.name} write BRESP\", last_bresp, {resp(r, 'b')});")
        written(r, data, int(strb, 16))

    def gate_value(r, f):
        """Value of the enable / mask field of flag f (all ones where the flag may interrupt)."""
        ref = f.irq_enable or f.irq_mask
        if not ref:
            return (1 << f.width) - 1
        er, ef = spec.ref_field(r, ref)
        v = state[(er.name, ef.name)]
        return v if f.irq_enable else ~v & ((1 << f.width) - 1)

    def irq_now():
        return int(any(state[(r.name, f.name)] & gate_value(r, f) for r in regs if not r.alias
                       for f in r.fields if f.irq))

    def gate(r, f, on):
        """Write the enable / mask field of flag f so that the flag may (on) or may not interrupt;
        False when its kind cannot get that value by a write."""
        er, ef = spec.ref_field(r, f.irq_enable or f.irq_mask)
        ones = (1 << ef.width) - 1
        want = ones if on == bool(f.irq_enable) else 0
        cur = state[(er.name, ef.name)]
        keep = _rw_bits(er, state, spec) & ~ef.mask
        if ef.kind in ("RW", "RS"):
            data = keep | (want << ef.lsb)
        elif ef.kind == "W1S":
            if want != ones and cur != want:
                return False
            data = keep | (want << ef.lsb)
        else:                                  # W1T: invert the bits that differ
            data = keep | ((cur ^ want) << ef.lsb)
        wr(er, data)
        return True

    for r in regs:
        for f in r.fields:
            if f.kind in ("RW",) + STORED_KINDS:
                state[(r.name, f.name)] = f.reset
            if f.kind in ("W1C",) + STICKY_KINDS:
                state[(r.name, f.name)] = 0

    en_ports = [n for d, w, n, c in ports if n.endswith("_swwe")]
    if en_ports:                       # bus writes allowed (swwe inputs 1; swwel inputs stay 0)
        for p in en_ports:
            swin[p] = 1
            a(f"        {p} = 1;")
        a("        @(posedge clk);")
    a("        // 1) Reset values")
    for r in regs:
        rd(r, f"{r.name} reset")
    a("")
    for r in regs:
        n = r.name.lower()
        rw = [f for f in r.fields if f.kind == "RW" and not r.alias]
        a(f"        // ---- {r.name}" + (f" (alias of {r.alias})" if r.alias else ""))
        if r.alias:
            prim = spec.primary(r)
            for f in sorted(r.fields, key=lambda f: f.lsb):
                if f.kind == "RO":
                    continue
                val = rnd.getrandbits(f.width) or 1
                wr(r, (val << f.lsb) | _rw_bits(r, state, spec))
                rd(r, f"{r.name}.{f.name} {f.kind}")
                rd(prim, f"{prim.name} after {r.name}.{f.name}")
                t, tf = target(r, f)
                a(f"        check(\"o_{fbase(t, tf)}\", o_{fbase(t, tf)}, 32'h{state[(t.name, tf.name)]:X});")
            if any(f.kind == "RO" for f in r.fields):
                rd(r, f"{r.name} view")
        # RO inputs
        for f in r.fields:
            if f.kind == "RO" and not r.alias:
                val = rnd.getrandbits(f.width) or 1
                inputs[(r.name, f.name)] = val
                a(f"        i_{fbase(r, f)} = {_hex(f.width, val)};")
        if any(f.kind == "RO" and f.sync for f in r.fields):
            a("        repeat (3) @(posedge clk);")
        if any(f.kind == "RO" for f in r.fields) and not r.alias:
            rd(r, f"{r.name} RO inputs")
        # RW full write
        if rw:
            val = 0
            for f in rw:
                fv = rnd.getrandbits(f.width) or 1
                val |= fv << f.lsb
            wr(r, val | _keep_bits(r, state), "F")
            rd(r, f"{r.name} RW write")
            for f in rw:
                a(f"        check(\"o_{fbase(r, f)}\", o_{fbase(r, f)}, 32'h{state[(r.name, f.name)]:X});")
            # byte-lane write: only lane 0
            val2 = 0
            for f in rw:
                val2 |= (rnd.getrandbits(f.width)) << f.lsb
            wr(r, val2 | _keep_bits(r, state), "1")
            rd(r, f"{r.name} WSTRB lane 0")
        # W1S / W1T / RS
        for f in sorted(r.fields, key=lambda f: f.lsb):
            if f.kind in STORED_KINDS and not r.alias:
                o = f"o_{fbase(r, f)}"
                for step in (1, 2):
                    val = rnd.getrandbits(f.width) or 1
                    wr(r, (val << f.lsb) | _rw_bits(r, state, spec))
                    a(f"        check(\"{o} {f.kind} {step}\", {o}, 32'h{state[(r.name, f.name)]:X});")
                    rd(r, f"{r.name}.{f.name} {f.kind} {step}")
                if f.kind == "RS":
                    a(f"        check(\"{o} set by read\", {o}, 32'h{(1 << f.width) - 1:X});")
                    rd(r, f"{r.name}.{f.name} RS after read")
        # PULSE
        for f in r.fields:
            if f.kind == "PULSE":
                p = f"o_{fbase(r, f)}"
                val = (1 << f.width) - 1
                a(f"        cnt_{p} = 0;")
                wr(r, (val << f.lsb) | _rw_bits(r, state, spec))
                a("        repeat (3) @(posedge clk);")
                a(f"        check(\"{p} one pulse\", cnt_{p}, 1);")
                a(f"        check(\"{p} value\", last_{p}, 32'h{val:X});")
                a(f"        check(\"{p} idle\", {p}, 0);")
        # fields the IP also writes: hwset, hwclr, we
        for f in sorted(r.fields, key=lambda f: f.lsb):
            if f.kind in HW_WRITE_KINDS and not r.alias and (f.hwset or f.hwclr or f.we):
                b = fbase(r, f)
                steps = []
                if f.hwset:
                    steps.append(("hwset", f"@(posedge clk) i_{b}_hwset <= 1; @(posedge clk) i_{b}_hwset <= 0;",
                                  (1 << f.width) - 1))
                if f.hwclr:
                    steps.append(("hwclr", f"@(posedge clk) i_{b}_hwclr <= 1; @(posedge clk) i_{b}_hwclr <= 0;", 0))
                if f.hwset and f.hwclr:           # both in one clock: hwset wins
                    steps.append(("hwset+hwclr", f"@(posedge clk) begin i_{b}_hwset <= 1; i_{b}_hwclr <= 1; end "
                                                 f"@(posedge clk) begin i_{b}_hwset <= 0; i_{b}_hwclr <= 0; end",
                                  (1 << f.width) - 1))
                if f.we:
                    v = rnd.getrandbits(f.width) or 1
                    steps.append(("we", f"i_{b} = {_hex(f.width, v)}; @(posedge clk) i_{b}_we <= 1; "
                                        f"@(posedge clk) i_{b}_we <= 0;", v))
                for k, line, v in steps:
                    a(f"        {line}")
                    state[(r.name, f.name)] = v
                    rd(r, f"{r.name}.{f.name} {k}")
                    a(f"        check(\"o_{b} after {k}\", o_{b}, 32'h{state[(r.name, f.name)]:X});")
        # field strobes: swmod (a write, or a read that changes the field), swacc (a read)
        for f in sorted(r.fields, key=lambda f: f.lsb):
            if r.alias:
                break
            b = fbase(r, f)
            if f.swmod:
                a(f"        cnt_o_{b}_swmod = 0;")
                once = int(f.kind == "RC" or sw_allowed(r, f))    # a blocked write gives none
                if f.kind == "RC":
                    rd(r, f"{r.name}.{f.name} swmod read")
                else:
                    wr(r, _rw_bits(r, state, spec))
                a("        repeat (2) @(posedge clk);")
                a(f"        check(\"o_{b}_swmod\", cnt_o_{b}_swmod, {once});")
                lanes = sum(1 << i for i in range(f.lsb // 8, f.msb // 8 + 1))
                if f.kind != "RC" and lanes != 0xF:       # a write of the other bytes only
                    a(f"        cnt_o_{b}_swmod = 0;")
                    wr(r, _rw_bits(r, state, spec), f"{~lanes & 0xF:X}")
                    a("        repeat (2) @(posedge clk);")
                    a(f"        check(\"o_{b}_swmod, other bytes written\", cnt_o_{b}_swmod, 0);")
                if f.kind not in READ_SIDE_EFFECT_KINDS:  # a read does not change the field
                    a(f"        cnt_o_{b}_swmod = 0;")
                    rd(r, f"{r.name}.{f.name} read, no swmod")
                    a("        repeat (2) @(posedge clk);")
                    a(f"        check(\"o_{b}_swmod after a read\", cnt_o_{b}_swmod, 0);")
            if f.swacc:
                a(f"        cnt_o_{b}_swacc = 0;")
                rd(r, f"{r.name}.{f.name} swacc read")
                a("        repeat (2) @(posedge clk);")
                a(f"        check(\"o_{b}_swacc\", cnt_o_{b}_swacc, 1);")
        # bus write enables (swwe / swwel): a write while blocked, then while allowed
        for f in sorted(r.fields, key=lambda f: f.lsb):
            if not (f.swwe or f.swwel) or r.alias:
                continue
            b, key, ones = fbase(r, f), (r.name, f.name), (1 << f.width) - 1
            if f.kind in ("W1C", "W0C") and f.intr_type:
                continue
            for on in (False, True):
                word = "allowed" if on else "blocked"
                if not _tb_set_sw(a, spec, r, f, on, state, inputs, swin, wr):
                    continue
                if f.swmod:
                    a(f"        cnt_o_{b}_swmod = 0;")
                if f.kind in ("W1C", "W0C"):
                    a(f"        i_{b} = {_hex(f.width, ones)}; @(posedge clk); i_{b} = 0; @(posedge clk);")
                    state[key] = ones
                    keep = _rw_bits(r, state, spec) & ~f.mask
                    wr(r, keep | (ones << f.lsb if f.kind == "W1C" else 0))
                    rd(r, f"{r.name}.{f.name} clear {word}")
                else:
                    v = ones if f.kind in ("W1S", "W1T") else ~state[key] & ones
                    wr(r, (_rw_bits(r, state, spec) & ~f.mask) | (v << f.lsb))
                    rd(r, f"{r.name}.{f.name} write {word}")
                    a(f"        check(\"o_{b} write {word}\", o_{b}, 32'h{state[key]:X});")
                if f.swmod:
                    a("        repeat (2) @(posedge clk);")
                    a(f"        check(\"o_{b}_swmod write {word}\", cnt_o_{b}_swmod, {int(on)});")
                for al in spec.regs:           # a write through an alias is blocked / allowed too
                    af = next((x for x in al.fields if x.name.upper() == f.name.upper()), None) \
                        if al.alias and spec.primary(al) is r else None
                    if af is None or af.kind == "RO":
                        continue
                    v = ~state[key] & ones if af.kind == "RW" else ones
                    wr(al, (_rw_bits(al, state, spec) & ~af.mask) | (v << af.lsb))
                    rd(r, f"{r.name}.{f.name} write {word} through {al.name}")
                    a(f"        check(\"o_{b} {word} through {al.name}\", o_{b}, 32'h{state[key]:X});")
        # counters
        for f in sorted(r.fields, key=lambda f: f.lsb):
            if f.counter and not r.alias:
                _tb_counter(a, r, f, state, rd, wr, lambda: _rw_bits(r, state, spec))
        # W1C / W0C / RC
        for f in r.fields:
            if f.kind in ("W1C",) + STICKY_KINDS and not r.alias and not f.counter:
                s = f"i_{fbase(r, f)}"
                val = (1 << f.width) - 1
                gated = bool(f.irq and (f.irq_enable or f.irq_mask))
                newstyle = bool(f.intr_type or f.hw == "rw" or gated)
                if gated:
                    gate(r, f, True)
                a(f"        @(posedge clk) {s} <= {_hex(f.width, val)}; @(posedge clk) {s} <= 0;")
                state[(r.name, f.name)] = val
                if newstyle:
                    # an edge input sets the flag up to a clock later
                    a("        repeat (2) @(posedge clk);")
                    if f.irq:
                        a(f"        check(\"o_irq set by {f.name}\", o_irq, {irq_now()});")
                    if f.hw == "rw":
                        a(f"        check(\"o_{fbase(r, f)} set\", o_{fbase(r, f)}, 32'h{val:X});")
                    if gated and gate(r, f, False):
                        a(f"        check(\"o_irq gated off ({f.name})\", o_irq, {irq_now()});")
                        gate(r, f, True)
                elif f.kind != "W1C":
                    a("        @(posedge clk);")
                    if f.irq:
                        a(f"        check(\"o_irq set by {f.name}\", o_irq, {irq_now()});")
                rd(r, f"{r.name}.{f.name} set")
                if f.irq and f.kind == "W1C" and not newstyle:
                    a(f"        check(\"o_irq set by {f.name}\", o_irq, {irq_now()});")
                if f.kind == "W1C":
                    wr(r, (val << f.lsb) | _rw_bits(r, state, spec))
                elif f.kind == "W0C":
                    wr(r, _rw_bits(r, state, spec) & ~f.mask)
                rd(r, f"{r.name}.{f.name} {f.kind}")
                if f.irq:
                    a(f"        check(\"o_irq cleared\", o_irq, {irq_now()});")
                if f.hw == "rw":
                    a(f"        check(\"o_{fbase(r, f)} cleared\", o_{fbase(r, f)}, 32'h{state[(r.name, f.name)]:X});")
                if f.intr_type:
                    # an input held high: only its edges set the flag (a level flag would set again)
                    def clear():
                        if f.kind == "W1C":
                            wr(r, (val << f.lsb) | _rw_bits(r, state, spec))
                        elif f.kind == "W0C":
                            wr(r, _rw_bits(r, state, spec) & ~f.mask)
                    for level, sets in ((val, ("posedge", "bothedge")), (0, ("negedge", "bothedge"))):
                        a(f"        @(posedge clk) {s} <= {_hex(f.width, level)}; repeat (3) @(posedge clk);")
                        state[(r.name, f.name)] = val if f.intr_type in sets else 0
                        rd(r, f"{r.name}.{f.name} input {'high' if level else 'low'} ({f.intr_type})")
                        clear()
                        rd(r, f"{r.name}.{f.name} cleared, input still {'high' if level else 'low'}")
        # strobes
        if r.wr_strobe:
            a(f"        cnt_o_{n}_wr = 0;")
            wr(r, _rw_bits(r, state, spec))
            a("        repeat (2) @(posedge clk);")
            a(f"        check(\"o_{n}_wr strobe\", cnt_o_{n}_wr, 1);")
        if r.rd_strobe:
            a(f"        cnt_o_{n}_rd = 0;")
            a(f"        axi_read(32'h{base_addr + r.offset:08X}, v);")
            if not r.alias:
                for f in r.fields:
                    if f.kind == "RC":
                        state[(r.name, f.name)] = 0
                    elif f.kind == "RS":
                        state[(r.name, f.name)] = (1 << f.width) - 1
            a("        repeat (2) @(posedge clk);")
            a(f"        check(\"o_{n}_rd strobe\", cnt_o_{n}_rd, 1);")
        a("")
    def fire(r, which, idle=False):
        """Drive the buffer trigger of r ("w" / "r") once, updating the model of what it touches;
        idle: only make a field trigger 0 (the steps before may leave it 1)."""
        t = getattr(r, which + "buffer_trigger")
        if idle:
            if t and t != "true" and spec.trigger_reg(r, t) is None:
                fr, ff = spec.ref_field(r, t)
                if ff.kind == "RO" and inputs.get((fr.name, ff.name), 0):
                    inputs[(fr.name, ff.name)] = 0
                    a(f"        i_{fbase(fr, ff)} = 0; repeat ({3 if ff.sync else 1}) @(posedge clk);")
                elif ff.kind == "RW" and state[(fr.name, ff.name)]:
                    wr(fr, _rw_bits(fr, state, spec) & ~ff.mask)
            return
        if t == "true":
            p = f"i_{r.name.lower()}_{which}buffer_trigger"
            a(f"        {p} = 1; @(posedge clk); #1 {p} = 0;")
            return
        tg = spec.trigger_reg(r, t)
        if tg is not None:
            if which == "w":
                wr(tg, _rw_bits(tg, state, spec), "0")    # no byte written: only the trigger
            else:
                rd(tg, f"{tg.name} read (trigger of {r.name})")
            return
        fr, ff = spec.ref_field(r, t)
        if ff.kind == "RO":
            n = 3 if ff.sync else 1
            inputs[(fr.name, ff.name)] = 1
            a(f"        i_{fbase(fr, ff)} = 1; repeat ({n}) @(posedge clk); #1 i_{fbase(fr, ff)} = 0; repeat ({n}) @(posedge clk);")
            inputs[(fr.name, ff.name)] = 0
            return
        keep = _rw_bits(fr, state, spec) & ~ff.mask
        wr(fr, keep | ff.mask)                           # RW: set, then cleared; PULSE: one pulse
        if ff.kind == "RW":
            wr(fr, keep)

    for r in spec.regs:
        if r.wordwise:
            _tb_wide(a, r, base_addr, rnd, lambda w, idle=False, r=r: fire(r, w, idle))
    entries = _tb_external(a, spec, exts, xmem, base_addr, rnd, regs, rd, expect) if exts else {}
    if spec.err_if_bad_rw:
        a("        // err_if_bad_rw: SLVERR for a write of a register with nothing to write / a read of one")
        a("        // with nothing to read")
        for r in spec.regs:
            if r.wordwise or r.external:
                continue
            if not r.sw_writable:
                wr(r, 0xFFFFFFFF)
                rd(r, f"{r.name} unchanged by the write")
            if not r.sw_readable:
                rd(r, f"{r.name} not readable", 0)
    # unused offset
    used = {r.index + k for r in spec.regs for k in range(r.slots)}
    hole = next((i for i in range(1 << spec.reg_aw) if i not in used), None)
    if hole is not None:
        a("        // Unused offset reads 0")
        a(f"        axi_read(32'h{base_addr + hole * 4:08X}, v); check(\"unused offset 0x{hole * 4:02X}\", v, 0);")
        if spec.has_err:
            e = 2 if spec.err_if_bad_addr else 0
            a(f"        check(\"unused offset RRESP\", last_rresp, {e});")
            a(f"        axi_write(32'h{base_addr + hole * 4:08X}, 32'hFFFFFFFF, 4'hF);"
              f" check(\"unused offset BRESP\", last_bresp, {e});")
    a("        // Final read-back of every register")
    for r in regs:
        rd(r, f"{r.name} final")
    for r in exts:
        for e in entries[r.name]:
            k, sfx = (0, "") if e is None else (e, f"[{e}]")
            a(f"        axi_read(32'h{base_addr + r.offset + 4 * k:08X}, v); check(\"{r.name}{sfx} final\", v, "
              f"32'h{xmem[r.name][k] & r.mask_of('RW', 'RO'):08X});")
    a("")
    a("        $display(\"%0d checks, %0d errors: %0s\", checks, errors, errors ? \"FAILED\" : \"PASSED\");")
    a("        $finish;")
    a("    end")
    a("    initial begin #2000000; $display(\"TIMEOUT\"); $finish; end")
    a("endmodule")
    a("`default_nettype wire")
    return "\n".join(L) + "\n"


MEM_STEP = 0x9E3779B1      # testbench memory window content: entry i = init ^ (i * MEM_STEP)


def _tb_mem_init(r, init):
    """Model of the testbench content of external register r: one value per entry (one for a register)."""
    return [(init ^ (i * MEM_STEP)) & 0xFFFFFFFF for i in range(r.mementries)] if r.mementries else [init]


def _tb_ext_model(a, r, init):
    """Testbench model of the IP behind external register r: the ack lat_<n> clocks after the
    request (0: in the clock of the request), rd_data only meaningful with rd_ack; a memory window
    holds an entry per address (o_<n>_addr)."""
    n, wr = r.name.lower(), bool(r.mask_of("RW"))
    if r.mementries:
        k = r.mem_aw - 2
        a(f"    // IP behind memory window {r.name}: ack lat_{n} clocks after the request (0: same clock)")
        a(f"    reg  [1:0]  lat_{n} = 0, cnt_{n} = 0;")
        a(f"    reg  [31:0] xmem_{n} [0:{r.mementries - 1}];")
        a(f"    reg  [31:0] bdat_{n} = 0, bbe_{n} = 0;")
        a(f"    reg  [{k - 1}:0]  badr_{n} = 0;")
        a(f"    integer     xi_{n};")
        a(f"    initial for (xi_{n} = 0; xi_{n} < {r.mementries}; xi_{n} = xi_{n} + 1) "
          f"xmem_{n}[xi_{n}] = 32'h{init:08X} ^ (xi_{n} * 32'h{MEM_STEP:08X});")
        cur, done = f"xmem_{n}[xa_{n}]", f"xmem_{n}[badr_{n}]"
        now = f"xmem_{n}[o_{n}_addr[{k + 1}:2]]"
    else:
        a(f"    // IP behind external register {r.name}: ack lat_{n} clocks after the request (0: same clock)")
        a(f"    reg  [1:0]  lat_{n} = 0, cnt_{n} = 0;")
        a(f"    reg  [31:0] xmem_{n} = 32'h{init:08X}, bdat_{n} = 0, bbe_{n} = 0;")
        cur = done = now = f"xmem_{n}"
    a(f"    reg         busy_{n} = 0, bwr_{n} = 0;")
    a(f"    integer     nreq_{n} = 0;")
    a(f"    wire        ack_{n} = lat_{n} == 0 ? o_{n}_req : busy_{n} && cnt_{n} == 0;")
    a(f"    wire        ackwr_{n} = lat_{n} == 0 ? o_{n}_req_is_wr : bwr_{n};")
    if r.mementries:
        a(f"    wire [{r.mem_aw - 3}:0]  xa_{n} = lat_{n} == 0 ? o_{n}_addr[{r.mem_aw - 1}:2] : badr_{n};")
    a(f"    assign i_{n}_rd_ack = ack_{n} && !ackwr_{n};")
    a(f"    assign i_{n}_rd_data = i_{n}_rd_ack ? {cur} : 32'hDEADBEEF;")
    if wr:
        a(f"    assign i_{n}_wr_ack = ack_{n} && ackwr_{n};")
    a("    always @(posedge clk) begin")
    a(f"        if (o_{n}_req) nreq_{n} = nreq_{n} + 1;")
    if wr:
        a(f"        if (o_{n}_req && lat_{n} == 0 && o_{n}_req_is_wr)")
        a(f"            {now} <= ({now} & ~o_{n}_wr_biten) | (o_{n}_wr_data & o_{n}_wr_biten);")
    a(f"        if (o_{n}_req && lat_{n} != 0) begin")
    a(f"            busy_{n} <= 1; bwr_{n} <= o_{n}_req_is_wr; cnt_{n} <= lat_{n} - 1;")
    if r.mementries:
        a(f"            badr_{n} <= o_{n}_addr[{r.mem_aw - 1}:2];")
    if wr:
        a(f"            bdat_{n} <= o_{n}_wr_data; bbe_{n} <= o_{n}_wr_biten;")
    a(f"        end else if (busy_{n}) begin")
    a(f"            if (cnt_{n} != 0) cnt_{n} <= cnt_{n} - 1;")
    a(f"            else begin")
    a(f"                busy_{n} <= 0;")
    if wr:
        a(f"                if (bwr_{n}) {done} <= ({done} & ~bbe_{n}) | (bdat_{n} & bbe_{n});")
    a("            end")
    a("        end")
    a("    end")
    a("")


def _tb_entries(r, rnd):
    """Entries the testbench uses: none for a register, the first, the last and one between for a window."""
    if not r.mementries:
        return [None]
    return sorted({0, r.mementries - 1, rnd.randrange(r.mementries)})


def _tb_external(a, spec, exts, xmem, base_addr, rnd, regs, rd, expect):
    """Testbench steps of the external registers: writes and reads with each ack latency, one request
    per access, and a write and a read at the same time. A memory window: on a few entries."""
    def resp(r, d):
        ok = r.sw_writable if d == "b" else r.sw_readable
        return 2 if spec.err_if_bad_rw and not ok else 0

    def at(r, e):
        """(address, model index, IP variable, label suffix) of entry e of r (None: a register)."""
        n = r.name.lower()
        if e is None:
            return base_addr + r.offset, 0, f"xmem_{n}", ""
        return base_addr + r.offset + 4 * e, e, f"xmem_{n}[{e}]", f"[{e}]"

    def xrd(r, label, e=None):
        n = r.name.lower()
        adr, i, _, sfx = at(r, e)
        a(f"        nreq_{n} = 0; axi_read(32'h{adr:08X}, v);"
          f" check(\"{label}{sfx}\", v, 32'h{xmem[r.name][i] & r.mask_of('RW', 'RO'):08X});")
        a(f"        check(\"{label}{sfx}: one request\", nreq_{n}, 1);")
        if spec.has_err:
            a(f"        check(\"{label}{sfx} RRESP\", last_rresp, {resp(r, 'r')});")

    def xwr(r, data, strb, label, e=None):
        n, m = r.name.lower(), r.mask_of("RW")
        adr, i, ip, sfx = at(r, e)
        lanes = sum(0xFF << (8 * i) for i in range(4) if strb >> i & 1)
        a(f"        nreq_{n} = 0; axi_write(32'h{adr:08X}, 32'h{data:08X}, 4'h{strb:X});")
        if m:
            a(f"        check(\"{label}{sfx}: one request\", nreq_{n}, 1);")
            xmem[r.name][i] = (xmem[r.name][i] & ~(lanes & m)) | (data & lanes & m)
            # the response comes with wr_ack: the IP holds the data then
            a(f"        check(\"{label}{sfx}: IP written\", {ip}, 32'h{xmem[r.name][i]:08X});")
        else:
            a(f"        check(\"{label}{sfx}: no request\", nreq_{n}, 0);")
        if spec.has_err:
            a(f"        check(\"{label}{sfx} BRESP\", last_bresp, {resp(r, 'b')});")

    entries = {}
    for r in exts:
        n = r.name.lower()
        es = entries[r.name] = _tb_entries(r, rnd)
        a(f"        // ---- {r.name} (" + (f"memory window, entries {', '.join(map(str, es))})" if r.mementries
                                          else "external)"))
        for e in es:
            xrd(r, f"{r.name} IP data", e)
        for lat in (0, 1, 3):
            a(f"        lat_{n} = {lat};")
            for e in es:
                xwr(r, rnd.getrandbits(32), 0xF, f"{r.name} write, ack +{lat}", e)
                xrd(r, f"{r.name} read, ack +{lat}", e)
            xwr(r, rnd.getrandbits(32), 0x5, f"{r.name} lanes 0+2, ack +{lat}", es[0])
            xrd(r, f"{r.name} after lanes 0+2, ack +{lat}", es[0])
            ro = r.mask_of("RO")
            if ro:
                for e in es:
                    _, i, ip, _ = at(r, e)
                    v = rnd.getrandbits(32) & ro
                    xmem[r.name][i] = (xmem[r.name][i] & ~ro) | v
                    a(f"        {ip} = ({ip} & 32'h{~ro & 0xFFFFFFFF:08X}) | 32'h{v:08X};")
                    xrd(r, f"{r.name} RO bits from the IP, ack +{lat}", e)
    # a write of an external register and a read at the same time
    w = next((r for r in exts if r.mask_of("RW")), None)
    if w is not None:
        o = next((r for r in exts if r is not w), None) or (regs[0] if regs else None)
        if o is not None:
            for r in exts:
                a(f"        lat_{r.name.lower()} = 3;")
            d = rnd.getrandbits(32)
            m = w.mask_of("RW")
            wa, wi, _, _ = at(w, entries[w.name][0])
            xmem[w.name][wi] = (xmem[w.name][wi] & ~m) | (d & m)
            if o.external:
                oa, oi, _, _ = at(o, entries[o.name][0])
                exp = xmem[o.name][oi] & o.mask_of("RW", "RO")
            else:
                oa, exp = base_addr + o.offset, expect(o)
            a(f"        // {w.name} written and {o.name} read at the same time")
            a("        fork")
            a(f"            axi_write(32'h{wa:08X}, 32'h{d:08X}, 4'hF);")
            a(f"            begin axi_read(32'h{oa:08X}, v);"
              f" check(\"{o.name} read during the write of {w.name}\", v, 32'h{exp:08X}); end")
            a("        join")
            xrd(w, f"{w.name} after the write with a read", entries[w.name][0])
    a("")
    return entries


def _tb_wide(a, r, base_addr, rnd, fire=None):
    """Testbench steps of a wide register (regwidth > 32): every word written and read back, byte
    strobes, the write buffer (nothing changes before the top word is written, then the bytes written
    change at once) and the read buffer (the words above the lowest one keep the value latched by its
    read while the inputs change). A register with a buffer trigger: _tb_trig."""
    if r.wbuffer_trigger or r.rbuffer_trigger:
        return _tb_trig(a, r, base_addr, rnd, fire)
    N, W, m = r.regwidth, r.words, r.mask_of("RW")
    ones = (1 << N) - 1
    st = {"val": r.reset_value & m, "pend": 0, "pv": 0, "rb": 0}
    inputs = {f.name: 0 for f in r.fields if f.kind == "RO"}

    def live():
        v = st["val"]
        for f in r.fields:
            if f.kind == "RO":
                v |= (inputs[f.name] << f.lsb) & f.mask
            elif f.kind == "CONST":
                v |= (f.reset << f.lsb) & f.mask
        return v

    def word(v, k):
        return (v >> (32 * k)) & 0xFFFFFFFF

    def addr(k):
        return f"32'h{base_addr + r.offset + 4 * k:08X}"

    def drive():
        for f in r.fields:
            if f.kind == "RO":
                inputs[f.name] = rnd.getrandbits(f.width)
                a(f"        i_{fbase(r, f)} = {_hex(f.width, inputs[f.name])};")
        a("        @(posedge clk);")

    def outs(label):
        for f in sorted(r.fields, key=lambda f: f.lsb):
            if f.kind != "RW":
                continue
            b, v = fbase(r, f), (st["val"] & f.mask) >> f.lsb
            for j in range((f.width + 31) // 32):
                hi = min(f.width, 32 * j + 32) - 1
                sl = "" if f.width <= 32 else f"[{hi}:{32 * j}]"
                a(f"        check(\"o_{b}{sl} {label}\", o_{b}{sl}, 32'h{(v >> (32 * j)) & 0xFFFFFFFF:X});")

    def read_all(label):
        """Read every word, the lowest first (with a read buffer: it latches the others)."""
        for k in range(W):
            if r.buffer_reads and k == 0:
                st["rb"] = live()
            v = st["rb"] if r.buffer_reads and k else live()
            a(f"        axi_read({addr(k)}, v); check(\"{r.name} word {k} {label}\", v, 32'h{word(v, k):08X});")

    def write(k, data, strb=0xF):
        a(f"        axi_write({addr(k)}, 32'h{data:08X}, 4'h{strb:X});")
        lanes = sum(0xFF << (8 * i) for i in range(4) if strb >> i & 1) << (32 * k)
        d = data << (32 * k)
        if r.buffer_writes and k < W - 1:
            st["pend"] = (st["pend"] & ~lanes) | (d & lanes)
            st["pv"] |= lanes
        elif r.buffer_writes:
            new = (st["val"] & ~st["pv"]) | (st["pend"] & st["pv"])
            st["val"] = ((new & ~lanes) | (d & lanes)) & m
            st["pv"] = 0
        else:
            st["val"] = ((st["val"] & ~lanes) | (d & lanes)) & m

    a(f"        // ---- {r.name} (regwidth {N}" + (", buffer_writes" if r.buffer_writes else "")
      + (", buffer_reads" if r.buffer_reads else "") + ")")
    read_all("reset")
    outs("reset")
    if inputs:
        drive()
        read_all("inputs")
    if m and r.buffer_writes:          # from the reset value: some bytes of the lower words, twice
        for k in range(W - 1):
            write(k, rnd.getrandbits(32), 0x5)
            write(k, rnd.getrandbits(32), 0x2)
        outs("bytes held")
        read_all("bytes held")
        write(W - 1, rnd.getrandbits(32), 0x8)
        outs("bytes committed")
        read_all("bytes committed")
    if m:
        for k in range(W):
            write(k, rnd.getrandbits(32))
            if r.buffer_writes and k < W - 1:
                outs(f"word {k} held")
                read_all(f"word {k} held")
        outs("all words written")
        read_all("all words written")
        write(0, rnd.getrandbits(32), 0x5)            # some bytes only
        if r.buffer_writes:
            outs("bytes held")
            write(W - 1, rnd.getrandbits(32), 0x2)
        outs("bytes written")
        read_all("bytes written")
        if r.buffer_writes:                           # the top word alone: the others keep their value
            write(W - 1, rnd.getrandbits(32))
            outs("top word alone")
            read_all("top word alone")
    if r.buffer_reads:
        if inputs:
            a(f"        axi_read({addr(0)}, v); check(\"{r.name} word 0 latch\", v, 32'h{word(live(), 0):08X});")
            st["rb"] = live()
            drive()                                   # new inputs: the latched words keep the old ones
            for k in range(1, W):
                a(f"        axi_read({addr(k)}, v); check(\"{r.name} word {k} latched\", v, 32'h{word(st['rb'], k):08X});")
            read_all("inputs changed")
        if m:
            a(f"        axi_read({addr(0)}, v); check(\"{r.name} word 0 latch\", v, 32'h{word(live(), 0):08X});")
            st["rb"] = live()
            write(W - 1, ~word(st["val"], W - 1) & 0xFFFFFFFF)   # a write after the latch
            for k in range(1, W):
                a(f"        axi_read({addr(k)}, v); check(\"{r.name} word {k} latched before the write\", v, 32'h{word(st['rb'], k):08X});")
            read_all("after the write")
    a("")


def _tb_trig(a, r, base_addr, rnd, fire):
    """Testbench steps of a register with a buffer trigger (wbuffer_trigger / rbuffer_trigger): with a
    write trigger every word is held until fire("w") commits the bytes written since the last commit;
    with a read trigger every word reads the value latched by the last fire("r") (0 after reset)."""
    N, W, m = r.regwidth, r.words, r.mask_of("RW")
    st = {"val": r.reset_value & m, "pend": 0, "pv": 0, "rb": 0}
    inputs = {f.name: 0 for f in r.fields if f.kind == "RO"}
    wt, rt = r.buffer_writes and bool(r.wbuffer_trigger), r.buffer_reads and bool(r.rbuffer_trigger)

    def live():
        v = st["val"]
        for f in r.fields:
            if f.kind == "RO":
                v |= (inputs[f.name] << f.lsb) & f.mask
            elif f.kind == "CONST":
                v |= (f.reset << f.lsb) & f.mask
        return v

    def word(v, k):
        return (v >> (32 * k)) & 0xFFFFFFFF

    def addr(k):
        return f"32'h{base_addr + r.offset + 4 * k:08X}"

    def drive():
        for f in r.fields:
            if f.kind == "RO":
                inputs[f.name] = rnd.getrandbits(f.width)
                a(f"        i_{fbase(r, f)} = {_hex(f.width, inputs[f.name])};")
        a("        @(posedge clk);")

    def outs(label):
        for f in sorted(r.fields, key=lambda f: f.lsb):
            if f.kind != "RW":
                continue
            b, v = fbase(r, f), (st["val"] & f.mask) >> f.lsb
            for j in range((f.width + 31) // 32):
                hi = min(f.width, 32 * j + 32) - 1
                sl = "" if f.width <= 32 else f"[{hi}:{32 * j}]"
                a(f"        check(\"o_{b}{sl} {label}\", o_{b}{sl}, 32'h{(v >> (32 * j)) & 0xFFFFFFFF:X});")

    def read_all(label):
        """Read every word, the lowest first (without a read trigger the lowest word may latch)."""
        for k in range(W):
            if r.buffer_reads and not rt and k == 0:
                st["rb"] = live()
            v = st["rb"] if rt or (r.buffer_reads and k) else live()
            a(f"        axi_read({addr(k)}, v); check(\"{r.name} word {k} {label}\", v, 32'h{word(v, k):08X});")

    def write(k, data, strb=0xF):
        a(f"        axi_write({addr(k)}, 32'h{data:08X}, 4'h{strb:X});")
        lanes = sum(0xFF << (8 * i) for i in range(4) if strb >> i & 1) << (32 * k)
        d = data << (32 * k)
        if wt or (r.buffer_writes and k < W - 1):
            st["pend"] = (st["pend"] & ~lanes) | (d & lanes)
            st["pv"] |= lanes
        elif r.buffer_writes:
            new = (st["val"] & ~st["pv"]) | (st["pend"] & st["pv"])
            st["val"] = ((new & ~lanes) | (d & lanes)) & m
            st["pv"] = 0
        else:
            st["val"] = ((st["val"] & ~lanes) | (d & lanes)) & m

    def commit(label):
        fire("w")
        st["val"] = ((st["val"] & ~st["pv"]) | (st["pend"] & st["pv"])) & m
        st["pv"] = 0
        outs(label)

    def latch(label):
        fire("r")
        st["rb"] = live()
        read_all(label)

    a(f"        // ---- {r.name} (regwidth {N}" + (", buffer_writes" if r.buffer_writes else "")
      + (", buffer_reads" if r.buffer_reads else "")
      + "".join(f", {k} = {getattr(r, k)}" for k in ("wbuffer_trigger", "rbuffer_trigger") if getattr(r, k)) + ")")
    for w in "wr":
        fire(w, True)
    if rt and r.rbuffer_trigger != "true":            # the steps before may have fired it: latch now
        latch("start")
    read_all("reset")
    outs("reset")
    if inputs:
        drive()
        read_all("inputs")
        if rt:
            latch("inputs latched")
            drive()                                   # new inputs: the latched value stays
            read_all("inputs changed")
            latch("inputs latched again")
    if m:
        for k in range(W):                            # every word, some bytes
            write(k, rnd.getrandbits(32), 0xA if k % 2 == 0 else 0x5)   # byte 0 keeps its reset value
        if wt:
            outs("held")
            read_all("held")
            commit("committed")
        else:
            outs("written")
        read_all("written")
        if rt:
            latch("written latched")
        for k in range(W):                            # every byte
            write(k, rnd.getrandbits(32))
        if wt:
            outs("held again")
            write(0, rnd.getrandbits(32), 0x2)        # a second write of a held word
            commit("committed again")
            write(W - 1, rnd.getrandbits(32), 0x4)    # held, no trigger: unchanged
            outs("held, no trigger")
            read_all("held, no trigger")
            commit("late commit")
        else:
            outs("written again")
        if rt:
            read_all("before the latch")
            latch("latched again")
        else:
            read_all("written again")
    a("")


def _tb_set_sw(a, spec, r, f, on, state, inputs, swin, wr):
    """Drive or write the swwe / swwel enable of field f so that the bus may (on) or may not write
    it; False when a write cannot give the enable field that value (a W1S field cannot be cleared)."""
    ref = f.swwe or f.swwel
    want = int(on) if f.swwe else int(not on)
    if ref == "true":
        p = f"i_{fbase(r, f)}_{'swwe' if f.swwe else 'swwel'}"
        swin[p] = want
        a(f"        {p} = {want}; @(posedge clk);")
        return True
    er, ef = spec.ref_field(r, ref)
    if ef.kind == "RO":
        inputs[(er.name, ef.name)] = want
        a(f"        i_{fbase(er, ef)} = {want}; repeat ({3 if ef.sync else 1}) @(posedge clk);")
        return True
    if state[(er.name, ef.name)] == want:
        return True
    if ef.kind == "W1S" and not want:
        return False
    keep = _rw_bits(er, state, spec) & ~ef.mask
    wr(er, keep | ((1 if ef.kind == "W1T" else want) << ef.lsb))      # W1T: a 1 inverts it
    return True


def _tb_counter(a, r, f, state, rd, wr, keep):
    """Testbench steps of a counter: incr, decr, both in one clock, saturation / wrap, thresholds,
    overflow / underflow strobes (state: the model, updated here; an RC read clears it in rd)."""
    b, w, top, key = fbase(r, f), f.width, (1 << f.width) - 1, (r.name, f.name)

    def count(inc, dec):
        raw = state[key] + (f.incr_step if inc else 0) - (f.decrvalue if dec else 0)
        if raw < 0:
            state[key] = 0 if f.decrsaturate else raw & top
            return 0, 1
        if raw > top:
            state[key] = top if f.incrsaturate else raw & top
            return 1, 0
        state[key] = raw
        return 0, 0

    def pulse(inc, dec, n, label):
        sigs = ([f"i_{b}_incr"] if inc else []) + ([f"i_{b}_decr"] if dec else [])
        for k in ("overflow", "underflow"):
            if getattr(f, k):
                a(f"        cnt_o_{b}_{k} = 0;")
        a(f"        @(posedge clk) begin {' '.join(s_ + ' <= 1;' for s_ in sigs)} end repeat ({n}) @(posedge clk); "
          + " ".join(s_ + " <= 0;" for s_ in sigs))
        a("        repeat (2) @(posedge clk);")
        flows = [0, 0]
        for _ in range(n):
            o, u = count(inc, dec)
            flows[0] += o
            flows[1] += u
        a(f"        check(\"o_{b} {label}\", o_{b}, 32'h{state[key]:X});")
        if f.incrthreshold is not None:
            a(f"        check(\"o_{b}_incrthreshold {label}\", o_{b}_incrthreshold, {int(state[key] >= f.incrthreshold)});")
        if f.decrthreshold is not None:
            a(f"        check(\"o_{b}_decrthreshold {label}\", o_{b}_decrthreshold, {int(state[key] <= f.decrthreshold)});")
        for k, v in zip(("overflow", "underflow"), flows):
            if getattr(f, k):
                a(f"        check(\"o_{b}_{k} {label}\", cnt_o_{b}_{k}, {v});")
        rd(r, f"{r.name}.{f.name} {label}")

    def load(v):                       # an RW counter: the bus writes its value
        wr(r, (keep() & ~f.mask) | (v << f.lsb))

    if f.kind == "RW":                 # thresholds at their boundary values
        for k, t, near in (("incrthreshold", f.incrthreshold, -1), ("decrthreshold", f.decrthreshold, 1)):
            if t is None:
                continue
            for v in (t + near, t):
                if 0 <= v <= top:
                    load(v)
                    hit = v >= t if k == "incrthreshold" else v <= t
                    a(f"        check(\"o_{b}_{k} at {v}\", o_{b}_{k}, {int(hit)});")
    if f.counts_up:
        pulse(True, False, 3, "incr x3")
    if f.counts_down:
        if f.kind == "RW":
            load(min(top, 3 * f.decrvalue))
        pulse(False, True, 2, "decr x2")
    if f.counts_up and f.counts_down:
        pulse(True, True, 1, "incr + decr")
    if f.counts_up and (f.incrsaturate or f.overflow):
        if f.kind == "RW":
            load(top)
            pulse(True, False, 1, "incr at the top")
        elif w <= 10:
            pulse(True, False, (top - state[key]) // f.incr_step + 1, "incr past the top")
    if f.counts_down and (f.decrsaturate or f.underflow):
        if f.kind == "RW":
            load(0)
        pulse(False, True, 1, "decr below 0")


def _keep_bits(reg, state):
    """Data bits outside the RW fields that leave the other fields as they are when written."""
    v = 0
    for f in reg.fields:
        if f.kind == "RS":
            v |= (state[(reg.name, f.name)] << f.lsb) & f.mask
        elif f.kind == "W0C":
            v |= f.mask
    return v


def _rw_bits(reg, state, spec=None):
    """Data that leaves every field of reg as it is (RW / RS values, 1 on W0C bits), so writes
    aimed at other fields keep them."""
    v = 0
    for f in reg.fields:
        if reg.alias:
            if f.kind == "RW":
                p = spec.primary(reg)
                pf = next(g for g in p.fields if g.name.upper() == f.name.upper())
                v |= (state[(p.name, pf.name)] << f.lsb) & f.mask
        elif f.kind == "RW":
            v |= (state[(reg.name, f.name)] << f.lsb) & f.mask
    return v | (0 if reg.alias else _keep_bits(reg, state))


# ============================================================================
def output_texts_names(spec: ModuleSpec, xlsx=True):
    """Names of every file generate_all() writes, in order (`xlsx`: with the Excel workbook)."""
    from . import regmap_xlsx
    m = spec.module
    names = vhdl_files(spec) + [f"{m}_regs.md", f"{m}.hdlspec.json", f"{m}.regspec.json"]
    return names + ([f"{m}_regmap.xlsx"] if xlsx and regmap_xlsx.available() else [])


def output_texts(spec: ModuleSpec, only=None, base=0):
    """{file name: text} of the generated text files, in output order; `only`: just that file.
    The VHDL files are made from the HDL spec alone (hdlspec.py: the register map reduced to
    what the code needs); the document also uses the descriptions. `base` is kept for the callers
    (the C header is made from the address map: cheader.py)."""
    from . import hdlspec as H
    m = spec.module
    d = H.ip_hdlspec(spec)
    files = {n: (lambda n=n: H.vhdl(d, n)) for n in H.vhdl_names(d)}
    files[f"{m}_regs.md"] = lambda: gen_markdown(spec)
    try:
        if only is not None:
            return files[only]()
        return {name: make() for name, make in files.items()}
    except H.HdlSpecError as exc:
        raise SpecError(str(exc)) from None


def vhdl_files(spec: ModuleSpec):
    """Names of the generated VHDL files (for previews)."""
    from . import hdlspec as H
    return H.vhdl_names(H.ip_hdlspec(spec))


def verilog_files(spec: ModuleSpec):
    """Names of the Verilog reference files (used by V5/equivalence tests)."""
    from . import hdlspec as H
    return H.verilog_names(H.ip_hdlspec(spec))


def generate_all(spec: ModuleSpec, outdir, base=0, xlsx=True):
    """Write every output file (output_texts_names); returns the list of paths. The Verilog files
    come from <module>.hdlspec.json (written too); <module>.regspec.json is the full register map
    (to open it again). `base`: the IP's address for Excel (not in either spec)."""
    from . import hdlspec as H
    errs = spec.validate()
    if errs:
        raise SpecError("\n".join(errs))
    os.makedirs(outdir, exist_ok=True)
    m = spec.module
    paths = []
    for name, text in output_texts(spec, base=base).items():
        p = os.path.join(outdir, name)
        with open(p, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        paths.append(p)
    p = os.path.join(outdir, f"{m}.hdlspec.json")
    H.save(H.ip_hdlspec(spec), p)
    paths.append(p)
    spec_path = os.path.join(outdir, f"{m}.regspec.json")
    spec.save(spec_path)
    paths.append(spec_path)
    from . import regmap_xlsx
    if xlsx and regmap_xlsx.available():
        paths.append(export_xlsx(spec, os.path.join(outdir, f"{m}_regmap.xlsx"), base))
    return paths


def hdl_designer_files(info, values=None):
    """<name>_pk.v (SLAVE/MASTER_AXI_REQ/RSP wrapper around the plain module, no parameters: the
    module's values are fixed in it, its defaults or `values`) and its instantiation template."""
    from . import axilpack
    name = f"{info['name']}_pk"
    pk_v = axilpack.gen_pack_wrapper(info, name, values)
    pk_info = axilpack.parse_module(pk_v, name)
    return {f"{name}.v": pk_v, f"{name}_inst.v": axilpack.gen_inst(pk_info)}


def hdl_files(spec: ModuleSpec):
    """Synthesis files of the IP, top first (the HDL Designer wrapper when it is generated)."""
    return [f"{spec.module}_pk.vhd", f"{spec.module}.vhd"] if spec.packed else [f"{spec.module}.vhd"]


def export_xlsx(spec: ModuleSpec, path, base=0):
    """Register map workbook (see regmap_xlsx.py); addresses follow the base cell in the sheet."""
    from . import regmap_xlsx
    return regmap_xlsx.export_xlsx([to_ipblock(spec, base)], path, tr("{0} register map").format(spec.module))


def main():
    import argparse
    ap = argparse.ArgumentParser(description="easyaxil-based AXI4-Lite wrapper generator")
    ap.add_argument("spec", nargs="?", help=".regspec.json file")
    ap.add_argument("-o", "--outdir", default="axilgen_out")
    ap.add_argument("--project", help="also add/replace the IP in this .axproj.json")
    ap.add_argument("--base", type=lambda t: int(t, 0), default=None,
                    help="the IP's bus address (testbench, Excel); default 0. The register "
                         "spec holds no address: in a project it is the IP's place in the address map")
    ap.add_argument("--dump-spec", metavar="FILE",
                    help="print the HDL spec(s) the Verilog is made from (hdlspec.py), as JSON, and write "
                         "nothing: of a .regspec.json, an .xbar.json or a project .axproj.json (every IP and "
                         "interconnect)")
    ap.add_argument("--pack", metavar="HDLFILE", help="write <module>_pk.vhd (or .v) packed REQ/RSP AXI wrapper")
    ap.add_argument("--module", help="module/entity name for --pack when the file has several")
    ap.add_argument("--set", action="append", default=[], metavar="NAME=VALUE",
                    help="--pack: parameter/generic value fixed in <module>_pk (default: the entity's default); repeatable")
    ap.add_argument("--unpacked", action="store_true", help="--xbar: same as --xbar-style signals")
    ap.add_argument("--xbar-style", choices=("packed", "signals"), default=None,
                    help="--xbar: signals = <name>.vhd with separate AXI ports only; "
                         "packed = also <name>_pk.vhd (HDL Designer, REQ/RSP per port); "
                         "default: the project's setting")
    ap.add_argument("--signals", action="store_true", help="IP: do not write the HDL Designer wrapper <module>_pk.vhd")
    ap.add_argument("--xbar", metavar="AXPROJ",
                    help="generate the axilxbar wrappers of a project (.axproj.json: every interconnect, the top one "
                         "and the one of each subsystem with more than one slave, with the project's module names and masters, "
                         "exactly as the System Builder does) or of one .xbar.json")
    ap.add_argument("--nm", type=int, default=None, help="--xbar: override the top interconnect's masters with "
                                                         "this many (hexbus, master1, ...)")
    ap.add_argument("--xbar-name", default=None, help="--xbar: override the top interconnect's module name")
    a = ap.parse_args()
    if a.dump_spec:
        from . import hdlspec as H, xbargen
        from .model import Project
        f = a.dump_spec
        if f.endswith(".xbar.json"):
            view = H.xbar_hdlspec(xbargen.XbarSpec.load(f))
        elif f.endswith(".regspec.json"):
            view = H.ip_hdlspec(ModuleSpec.load(f))
        else:
            view = H.project_hdlspecs(Project.load(f))
        print(json.dumps(view, indent=2, ensure_ascii=False))
        return
    if a.pack:
        values = {}
        for item in a.set:
            k, sep, v = item.partition("=")
            if not sep or not k.strip():
                ap.error(f"--set {item}: NAME=VALUE expected")
            values[k.strip()] = v.strip()
        os.makedirs(a.outdir, exist_ok=True)
        if a.pack.lower().endswith((".vhd", ".vhdl")):
            from . import vhdlparse as VP
            ent = VP.parse_entity_file(a.pack, a.module)
            text = VP.gen_vhdl_pack_wrapper(ent, f"{ent.name}_pk", values or None)
            out = os.path.join(a.outdir, f"{ent.name}_pk.vhd")
        else:
            from . import axilpack
            name, text = axilpack.pack_file(a.pack, a.module, values=values)
            out = os.path.join(a.outdir, f"{name}_pk.v")
        with open(out, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        print(out)
        return
    if a.xbar:
        from . import addrmap, xbargen
        from .model import Project
        style = "signals" if a.unpacked else a.xbar_style
        if a.xbar.endswith(".xbar.json"):
            xs = xbargen.XbarSpec.load(a.xbar)
            xs.style = style or xs.style
            specs, errs = [xs], xs.validate()
        else:
            proj = Project.load(a.xbar)
            ic = dict(proj.interconnect or {})
            if a.xbar_name:
                ic["module"] = a.xbar_name
            if a.nm:
                ic["masters"] = [{"name": "hexbus"}] + [{"name": f"master{i}"} for i in range(1, a.nm)]
            if style:
                ic["style"] = style
            proj.interconnect = ic
            try:
                addrmap.readdress(proj)
            except ValueError as exc:
                raise SystemExit(f"error: {exc}")
            lv = addrmap.xbar_levels(proj)
            specs = [addrmap.xbar_spec(proj, b) for b in lv]
            errs = list(addrmap.validate(proj))
            for b, xs in zip(lv, specs):
                where = "" if b is None else f"{xs.module}: "
                errs += [where + e for e in (xs.validate() if xs.slaves else [tr("no slaves")]) if e not in errs]
        if errs:
            raise SystemExit("\n".join("error: " + e for e in errs))
        for xs in specs:
            for p in xbargen.write_xbar(xs, a.outdir):
                print(p)
        return
    if not a.spec:
        ap.error("a .regspec.json file is required")
    spec = ModuleSpec.load(a.spec)
    if a.signals:
        spec.packed = False
    errs = spec.validate()
    if errs:
        raise SystemExit("\n".join("error: " + e for e in errs))
    for p in generate_all(spec, a.outdir, a.base or 0):
        print(p)
    if a.project:
        add_to_project(spec, a.project, replace=True, base=a.base)
        print("added to", a.project)


if __name__ == "__main__":
    main()
