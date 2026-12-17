"""
axilgen_vhdl.py - VHDL-93 AXI4-Lite register wrapper generator

Generates a strict VHDL-93 slave entity + architecture matching
axilgen.gen_verilog(spec) clock by clock once reset is released, following
docs/VHDL_CODING_RULES.md and docs/RESET_STANDARD.md.

Supports the full ModuleSpec feature set: regular registers (RW, RO, CONST,
PULSE, W1C, W1S, W1T, W0C, RC, RS), aliases, wr/rd strobes, 2-FF sync inputs,
irq + intr_type + enable/mask, hwset/hwclr/we, swmod/swacc, hw=rw, swwe/swwel,
err_if_bad_addr / err_if_bad_rw, counter fields, wide/buffered registers with
buffer triggers, external registers, and memory windows.
"""

from .axilgen import (
    FLAG_KINDS,
    HW_WRITE_KINDS,
    READ_SIDE_EFFECT_KINDS,
    STICKY_KINDS,
    STORED_KINDS,
    FieldSpec,
    ModuleSpec,
    RegSpec,
    SpecError,
    _user_ports,
    fbase,
)


def _vhdl_hex32(val: int) -> str:
    return f'x"{val & 0xFFFFFFFF:08X}"'


def _vhdl_bin(width: int, val: int) -> str:
    if width == 1:
        return f"'{val & 1}'"
    return f'"{val & ((1 << width) - 1):0{width}b}"'


def _vhdl_lit(width: int, val: int) -> str:
    """Strict VHDL-93 literal matching exact bit width."""
    v = val & ((1 << width) - 1)
    if width == 1:
        return f"'{v}'"
    if width % 4 == 0:
        return f'x"{v:0{width // 4}X}"'
    return f'"{v:0{width}b}"'


def _vhdl_slv_lit(width: int, val: int) -> str:
    """Strict VHDL-93 std_logic_vector literal (always quoted string, even for width 1)."""
    v = val & ((1 << width) - 1)
    if width % 4 == 0:
        return f'x"{v:0{width // 4}X}"'
    return f'"{v:0{width}b}"'


def _ascii(text: str) -> str:
    """Ensure 7-bit ASCII only for strict VHDL-93 comments."""
    return text.encode("ascii", "replace").decode("ascii")


def _vhdl_type(width: int) -> str:
    return "std_logic" if width == 1 else f"std_logic_vector({width - 1} downto 0)"


def _vhdl_slice(sig: str, f: FieldSpec) -> str:
    if f.width == 1:
        return f"{sig}({f.lsb})"
    return f"{sig}({f.msb} downto {f.lsb})"


def _vhdl_zero(width: int) -> str:
    return "'0'" if width == 1 else f'"{ "0" * width }"'


def _vhdl_concat(reg: RegSpec, read_val: dict, width: int = 32) -> str:
    """width-bit VHDL expression for register read-back, matching axilgen._concat."""
    shared = [
        f
        for f in reg.fields
        if f.kind == "PULSE"
        and not reg.alias
        and any(g is not f and (g.mask & f.mask) for g in reg.fields)
    ]
    fields = sorted((f for f in reg.fields if f not in shared), key=lambda f: -f.lsb)
    # Check if every contributing field is a constant (no signal references)
    if all(read_val[(reg.name, f.name)] is None or f.kind == "CONST" for f in fields):
        val = 0
        for f in fields:
            if f.kind == "CONST":
                val |= (f.reset << f.lsb) & f.mask
        return _vhdl_slv_lit(width, val)

    parts = []
    pos = width
    for f in fields:
        if f.msb + 1 < pos:
            parts.append(_vhdl_zero(pos - f.msb - 1))
        expr = read_val[(reg.name, f.name)]
        parts.append(expr if expr is not None else _vhdl_zero(f.width))
        pos = f.lsb
    if pos > 0:
        parts.append(_vhdl_zero(pos))
    if len(parts) == 1:
        # A full-width field is already std_logic_vector(width-1 downto 0)
        return parts[0]
    return " & ".join(parts)


def _vhdl_concat_kind(reg: RegSpec, src: dict) -> str:
    """32-bit VHDL expression placing src[field_name] in each field's bits, zeros elsewhere."""
    parts = []
    pos = 32
    for f in sorted((f for f in reg.fields if f.name in src), key=lambda f: -f.lsb):
        if f.msb + 1 < pos:
            parts.append(_vhdl_zero(pos - f.msb - 1))
        parts.append(src[f.name])
        pos = f.lsb
    if pos > 0:
        parts.append(_vhdl_zero(pos))
    if len(parts) == 1:
        return parts[0]
    return " & ".join(parts)


def _dedup(seq):
    seen = set()
    out = []
    for item in seq:
        if item not in seen:
            seen.add(item)
            out.append(item)
    return out


def _hit_vhdl(r: RegSpec, idx_sig: str, aw: int):
    """VHDL boolean condition that idx_sig hits register r (None if whole-map mem window)."""
    if not r.mementries:
        return f"{idx_sig} = {_vhdl_slv_lit(aw, r.index)}"
    k = r.mementries.bit_length() - 1
    if k >= aw:
        return None
    return f"{idx_sig}(REG_AW-1 downto {k}) = {_vhdl_slv_lit(aw - k, r.index >> k)}"


def gen_vhdl(spec: ModuleSpec) -> str:
    """Generate a single-file VHDL-93 AXI4-Lite register slave for spec."""
    errs = spec.validate(hdl_only=True)
    if errs:
        raise SpecError("\n".join(errs))

    m = spec.module
    aw = spec.reg_aw
    all_regs = spec.regs
    wide = [r for r in all_regs if r.wordwise]
    exts = spec.externals
    ext_w = [r for r in exts if r.mask_of("RW")]
    regs = [r for r in all_regs if not r.wordwise and not r.external]
    n = lambda r: r.name.lower()

    rw = [r for r in regs if r.mask_of("RW")]
    pulse = [r for r in regs if r.mask_of("PULSE")]
    w1c = [r for r in regs if r.mask_of("W1C")]
    stored = [r for r in regs if r.mask_of(*STORED_KINDS)]
    sticky = [r for r in regs if r.mask_of(*STICKY_KINDS)]
    aliases = [r for r in regs if r.alias]
    counters = [
        (r, f)
        for r in regs
        if not r.alias
        for f in sorted(r.fields, key=lambda f: f.lsb)
        if f.counter
    ]

    def hw_fields(r, kinds):
        return [
            f
            for f in sorted(r.fields, key=lambda f: f.lsb)
            if f.kind in kinds and (f.hwset or f.hwclr or f.we) and not r.alias
        ]

    def alias_writes(prim, mask):
        return [
            al
            for al in aliases
            if spec.primary(al) is prim
            and (al.alias_mask("RW", "W1S", "W1C", "W1T") & mask)
        ]

    rw_hw = [r for r in rw if hw_fields(r, ("RW",))]
    rw_plain = [r for r in rw if r not in rw_hw]
    gated = [r for r in regs if any(f.swwe or f.swwel for f in r.fields)]
    edges = [
        (r, f)
        for r in regs
        for f in sorted(r.fields, key=lambda f: f.lsb)
        if f.kind in FLAG_KINDS and f.intr_type and not r.alias
    ]
    syncs = [
        (r, f)
        for r in regs
        for f in sorted(r.fields, key=lambda f: f.lsb)
        if f.kind == "RO" and f.sync
    ]
    strobes = [
        (r, k)
        for r in regs
        for k, on in (("wr", r.wr_strobe), ("rd", r.rd_strobe))
        if on
    ]
    fstrobes = [
        (r, f, k)
        for r in regs
        if not r.alias
        for f in sorted(r.fields, key=lambda f: f.lsb)
        for k, on in (("swmod", f.swmod), ("swacc", f.swacc))
        if on
    ]

    has_full_mem = any(r.mementries and (r.mementries.bit_length() - 1) >= aw for r in exts)

    # Determine which optional helpers/signals are actually referenced so -Wall stays silent
    uses_numeric_std = bool(counters)
    uses_expand_be = any(r.mask_of("RW") and r.buffer_writes for r in wide) or bool(ext_w)
    uses_wskd_strobed = (
        bool(pulse)
        or bool(w1c)
        or any(r.mask_of("W1S", "W1T") for r in stored)
        or any(al.alias_mask("W1S", "W1C", "W1T") for al in aliases)
    )
    uses_wskd_nstrobed = any(r.mask_of("W0C") for r in sticky)
    uses_apply_wstrb = (
        uses_wskd_strobed
        or uses_wskd_nstrobed
        or bool(rw)
        or any(r.mask_of("RS") for r in stored)
        or any(al.alias_mask("RW") for al in aliases)
        or any(f.kind == "RW" for _, f in counters)
        or any(r.mask_of("RW") for r in wide)
    )
    uses_rd_mux_proc = bool(regs) or bool(wide)
    uses_aw_idx = (
        bool(rw)
        or bool(pulse)
        or bool(w1c)
        or bool(stored)
        or any(r.mask_of("W0C") for r in sticky)
        or any(k == "wr" for _, k in strobes)
        or any(f.kind not in ("RO", "RC") for _, f, _ in fstrobes)
        or any(f.kind == "RW" for _, f in counters)
        or any(r.mask_of("RW") for r in wide)
        or any(
            r.buffer_writes and r.wbuffer_trigger and spec.trigger_reg(r, r.wbuffer_trigger) is not None
            for r in wide
        )
        or any(_hit_vhdl(r, "aw_idx", aw) is not None for r in ext_w)
        or (spec.has_err and not has_full_mem)
    )
    uses_ar_idx = (
        uses_rd_mux_proc
        or any(r.mask_of("RS") for r in stored)
        or any(r.mask_of("RC") for r in sticky)
        or any(f.kind == "RC" for _, f in counters)
        or any(k == "rd" for _, k in strobes)
        or any(k == "swacc" or f.kind in READ_SIDE_EFFECT_KINDS for _, f, k in fstrobes)
        or any(r.buffer_reads and not r.rbuffer_trigger for r in wide)
        or any(
            r.buffer_reads and r.rbuffer_trigger and spec.trigger_reg(r, r.rbuffer_trigger) is not None
            for r in wide
        )
        or any(_hit_vhdl(r, "ar_idx", aw) is not None for r in exts)
        or (spec.has_err and not has_full_mem)
    )
    uses_zero_word = uses_wskd_strobed or uses_wskd_nstrobed

    # ------------------------------------------------------------------ header
    H = [
        "--------------------------------------------------------------------------------",
        f"-- Entity      : {m}",
        "-- Standard    : VHDL-93",
        "-- Description : AXI4-Lite register file generated from its HDL spec by AXIL Studio",
        "--               (axilgen_vhdl). Matches axilgen.gen_verilog clock by clock after reset.",
        "-- Reset       : S_AXI_ARESETN is asynchronous active-low (RST-01, RST-09, RST-13).",
        "--               axil_read_data is reset only when OPT_LOWPOWER is true (RST-11).",
        "--               No signal initial values (RST-07).",
        f"-- Address map : word address bits [{aw + 1}:2] decoded (repeats every 0x{spec.span:X} bytes).",
        "--               With OPT_SKIDBUFFER = true, entity work.skidbuffer is required.",
    ]
    if spec.has_err:
        errs_txt = ", ".join(
            k for k in ("err_if_bad_addr", "err_if_bad_rw") if getattr(spec, k)
        )
        H.append(f"-- SLVERR      : {errs_txt}")
    H.append("--")
    H.append("-- Register map:")
    for r in all_regs:
        strobe_txt = (
            (" wr_strobe" if r.wr_strobe else "")
            + (" rd_strobe" if r.rd_strobe else "")
            + (f" alias of {r.alias}" if r.alias else "")
            + (f" regwidth {r.regwidth}" if r.words > 1 else "")
            + (" buffer_writes" if r.buffer_writes else "")
            + (" buffer_reads" if r.buffer_reads else "")
            + "".join(
                f" {k} = {getattr(r, k)}"
                for k in ("wbuffer_trigger", "rbuffer_trigger")
                if getattr(r, k)
            )
            + (" external" if r.external else "")
            + (f" mementries {r.mementries}" if r.mementries else "")
        )
        H.append(f"--   0x{r.offset:02X}  {r.name:<16} {r.access}{strobe_txt}")
        for f in sorted(r.fields, key=lambda f: -f.lsb):
            extra = (" irq" if f.irq else "") + (" sync" if f.sync else "")
            H.append(f"--          {f.bits:<8} {f.name:<16} {f.kind:<5}{extra}".rstrip())
    H.append("--------------------------------------------------------------------------------")
    H.append("")
    H.append("library ieee;")
    H.append("use ieee.std_logic_1164.all;")
    if uses_numeric_std:
        H.append("use ieee.numeric_std.all;")
    H.append("")

    # ------------------------------------------------------------------ entity
    user_ports = _user_ports(spec)
    E = [
        f"entity {m} is",
        "    generic (",
        f"        C_AXI_ADDR_WIDTH : positive range {spec.min_addr_width} to integer'high := 32;",
        "        OPT_SKIDBUFFER   : boolean := false;",
        "        OPT_LOWPOWER     : boolean := false",
        "    );",
        "    port (",
        "        S_AXI_ACLK    : in  std_logic;",
        "        S_AXI_ARESETN : in  std_logic;",
        "        S_AXI_AWVALID : in  std_logic;",
        "        S_AXI_AWREADY : out std_logic;",
        "        S_AXI_AWADDR  : in  std_logic_vector(C_AXI_ADDR_WIDTH-1 downto 0);",
        "        S_AXI_AWPROT  : in  std_logic_vector(2 downto 0);",
        "        S_AXI_WVALID  : in  std_logic;",
        "        S_AXI_WREADY  : out std_logic;",
        "        S_AXI_WDATA   : in  std_logic_vector(31 downto 0);",
        "        S_AXI_WSTRB   : in  std_logic_vector(3 downto 0);",
        "        S_AXI_BVALID  : out std_logic;",
        "        S_AXI_BREADY  : in  std_logic;",
        "        S_AXI_BRESP   : out std_logic_vector(1 downto 0);",
        "        S_AXI_ARVALID : in  std_logic;",
        "        S_AXI_ARREADY : out std_logic;",
        "        S_AXI_ARADDR  : in  std_logic_vector(C_AXI_ADDR_WIDTH-1 downto 0);",
        "        S_AXI_ARPROT  : in  std_logic_vector(2 downto 0);",
        "        S_AXI_RVALID  : out std_logic;",
        "        S_AXI_RREADY  : in  std_logic;",
        "        S_AXI_RDATA   : out std_logic_vector(31 downto 0);",
        "        S_AXI_RRESP   : out std_logic_vector(1 downto 0)"
        + (";" if user_ports else ""),
    ]
    for i, (direction, width, pname, comment) in enumerate(user_ports):
        vhdl_dir = "out" if direction == "output" else "in "
        sep = ";" if i < len(user_ports) - 1 else ""
        E.append(
            f"        {pname:<24} : {vhdl_dir} {_vhdl_type(width)}{sep} -- {_ascii(comment)}"
        )
    E.extend(["    );", f"end entity {m};", ""])

    # ------------------------------------------------------------ architecture
    # Track IRQ / or_reduce usage up front before emitting declarations
    read_val = {}
    irq_flags = []
    for r in regs:
        if r.alias:
            continue
        for f in sorted(r.fields, key=lambda f: f.lsb):
            b = fbase(r, f)
            if f.counter:
                read_val[(r.name, f.name)] = (
                    f"c_{b}(0)" if f.width == 1 else f"std_logic_vector(c_{b})"
                )
            elif f.kind in STORED_KINDS:
                read_val[(r.name, f.name)] = _vhdl_slice(f"s_{n(r)}", f)
            elif f.kind in STICKY_KINDS:
                sl = _vhdl_slice(f"k_{n(r)}", f)
                read_val[(r.name, f.name)] = sl
                if f.irq:
                    irq_flags.append((r, f, sl))
            elif f.kind == "RW":
                read_val[(r.name, f.name)] = _vhdl_slice(f"r_{n(r)}", f)
            elif f.kind == "PULSE":
                read_val[(r.name, f.name)] = None
            elif f.kind == "W1C":
                sl = _vhdl_slice(f"f_{n(r)}", f)
                read_val[(r.name, f.name)] = sl
                if f.irq:
                    irq_flags.append((r, f, sl))
            elif f.kind == "RO":
                read_val[(r.name, f.name)] = f"s2_{b}" if f.sync else f"i_{b}"
            elif f.kind == "CONST":
                read_val[(r.name, f.name)] = _vhdl_lit(f.width, f.reset)
    for r in wide:
        rn = n(r)
        for f in sorted(r.fields, key=lambda f: f.lsb):
            b = fbase(r, f)
            if f.kind == "RW":
                read_val[(r.name, f.name)] = _vhdl_slice(f"r_{rn}", f)
            elif f.kind == "RO":
                read_val[(r.name, f.name)] = f"i_{b}"
            elif f.kind == "CONST":
                read_val[(r.name, f.name)] = _vhdl_lit(f.width, f.reset)
    for al in aliases:
        prim = spec.primary(al)
        for f in al.fields:
            pf = next(p for p in prim.fields if p.name.upper() == f.name.upper())
            read_val[(al.name, f.name)] = read_val[(prim.name, pf.name)]

    uses_or_reduce = any(f.width > 1 for _, f, _ in irq_flags)

    D = [
        f"architecture rtl of {m} is",
        "",
        "    constant C_AXI_DATA_WIDTH : positive := 32;",
        "    constant ADDRLSB          : natural  := 2;",
        "    constant AW               : positive := C_AXI_ADDR_WIDTH - ADDRLSB;",
        f"    constant REG_AW           : positive := {aw};",
    ]
    if uses_zero_word:
        D.append("    constant C_ZERO_WORD      : std_logic_vector(31 downto 0) := (others => '0');")
    D.append("")

    if uses_apply_wstrb:
        D.extend([
            "    function apply_wstrb(prior_data : std_logic_vector(31 downto 0);",
            "                         new_data   : std_logic_vector(31 downto 0);",
            "                         wstrb      : std_logic_vector(3 downto 0))",
            "        return std_logic_vector is",
            "        variable r : std_logic_vector(31 downto 0);",
            "    begin",
            "        for k in 0 to 3 loop",
            "            if wstrb(k) = '1' then",
            "                r(k*8+7 downto k*8) := new_data(k*8+7 downto k*8);",
            "            else",
            "                r(k*8+7 downto k*8) := prior_data(k*8+7 downto k*8);",
            "            end if;",
            "        end loop;",
            "        return r;",
            "    end function apply_wstrb;",
            "",
        ])

    if uses_or_reduce:
        D.extend([
            "    function or_reduce(v : std_logic_vector) return std_logic is",
            "        variable r : std_logic := '0';",
            "    begin",
            "        for k in v'range loop",
            "            r := r or v(k);",
            "        end loop;",
            "        return r;",
            "    end function or_reduce;",
            "",
        ])

    if uses_expand_be:
        D.extend([
            "    function expand_be(be : std_logic_vector) return std_logic_vector is",
            "        variable b : std_logic_vector(be'length - 1 downto 0);",
            "        variable r : std_logic_vector(8 * be'length - 1 downto 0);",
            "    begin",
            "        b := be;",
            "        for k in b'range loop",
            "            if b(k) = '1' then",
            "                r(k*8+7 downto k*8) := (others => '1');",
            "            else",
            "                r(k*8+7 downto k*8) := (others => '0');",
            "            end if;",
            "        end loop;",
            "        return r;",
            "    end function expand_be;",
            "",
        ])

    D.extend([
        "    -- AXI-lite signaling",
        "    signal awready          : std_logic;",
        "    signal wready           : std_logic;",
        "    signal arready          : std_logic;",
        "    signal axil_write_ready : std_logic;",
        "    signal awskd_addr       : std_logic_vector(AW-1 downto 0);",
        "    signal wskd_data        : std_logic_vector(31 downto 0);",
        "    signal wskd_strb        : std_logic_vector(3 downto 0);",
        "    signal axil_bvalid      : std_logic;",
        "    signal axil_read_ready  : std_logic;",
        "    signal arskd_addr       : std_logic_vector(AW-1 downto 0);",
        "    signal axil_read_data   : std_logic_vector(31 downto 0);",
        "    signal axil_read_valid  : std_logic;",
        "    signal rd_mux_data      : std_logic_vector(31 downto 0);",
    ])
    if uses_ar_idx:
        D.append("    signal ar_idx           : std_logic_vector(REG_AW-1 downto 0);")
    if uses_aw_idx:
        D.append("    signal aw_idx           : std_logic_vector(REG_AW-1 downto 0);")
    if uses_wskd_strobed:
        D.append("    signal wskd_strobed     : std_logic_vector(31 downto 0);")
    if uses_wskd_nstrobed:
        D.append("    signal wskd_nstrobed    : std_logic_vector(31 downto 0);")
    if spec.has_err:
        D.append("    signal axil_bresp       : std_logic_vector(1 downto 0);")
        D.append("    signal axil_rresp       : std_logic_vector(1 downto 0);")
    D.append("")

    # Register & field signals
    if gated:
        D.append("    -- Bus write enables (swwe / swwel)")
        for r in gated:
            D.append(f"    signal swb_{n(r)} : std_logic_vector(31 downto 0);")
    if rw:
        D.append("    -- RW fields")
        for r in rw:
            D.append(f"    signal r_{n(r)}      : std_logic_vector(31 downto 0);")
            D.append(f"    signal wskd_r_{n(r)} : std_logic_vector(31 downto 0);")
        for r in rw_hw:
            D.append(f"    signal r_next_{n(r)} : std_logic_vector(31 downto 0);")
    if pulse:
        D.append("    -- PULSE fields")
        for r in pulse:
            D.append(f"    signal p_{n(r)} : std_logic_vector(31 downto 0);")
    if edges:
        D.append("    -- Edge-detect flag inputs")
        for r, f in edges:
            b = fbase(r, f)
            D.append(f"    signal e_{b} : {_vhdl_type(f.width)};")
    if w1c:
        D.append("    -- W1C flags")
        for r in w1c:
            D.append(f"    signal f_{n(r)}       : std_logic_vector(31 downto 0);")
            D.append(f"    signal w1c_set_{n(r)} : std_logic_vector(31 downto 0);")
    if stored:
        D.append("    -- W1S / W1T / RS fields")
        for r in stored:
            D.append(f"    signal s_{n(r)}      : std_logic_vector(31 downto 0);")
            D.append(f"    signal s_next_{n(r)} : std_logic_vector(31 downto 0);")
    if sticky:
        D.append("    -- W0C / RC flags")
        for r in sticky:
            D.append(f"    signal k_{n(r)}     : std_logic_vector(31 downto 0);")
            D.append(f"    signal k_set_{n(r)} : std_logic_vector(31 downto 0);")
    if syncs:
        D.append("    -- 2-FF RO input synchronizers (RST-24)")
        for r, f in syncs:
            b = fbase(r, f)
            D.append(f"    signal s1_{b} : {_vhdl_type(f.width)};")
            D.append(f"    signal s2_{b} : {_vhdl_type(f.width)};")
        D.append("    attribute altera_attribute : string;")
        D.append("    attribute syn_preserve     : boolean;")
        for r, f in syncs:
            b = fbase(r, f)
            D.append(
                f'    attribute altera_attribute of s1_{b} : signal is '
                '"-name ADV_NETLIST_OPT_ALLOWED NEVER_ALLOW; '
                '-name SYNCHRONIZER_IDENTIFICATION FORCED; '
                '-name DONT_MERGE_REGISTER ON; -name PRESERVE_REGISTER ON";'
            )
            D.append(
                f'    attribute altera_attribute of s2_{b} : signal is '
                '"-name ADV_NETLIST_OPT_ALLOWED NEVER_ALLOW; '
                '-name DONT_MERGE_REGISTER ON; -name PRESERVE_REGISTER ON";'
            )
            D.append(f"    attribute syn_preserve of s1_{b} : signal is true;")
            D.append(f"    attribute syn_preserve of s2_{b} : signal is true;")
    if strobes:
        D.append("    -- Access strobes")
        for r, k in strobes:
            D.append(f"    signal stb_{n(r)}_{k} : std_logic;")
    if fstrobes:
        D.append("    -- Field strobes (swmod / swacc)")
        for r, f, k in fstrobes:
            b = fbase(r, f)
            D.append(f"    signal stb_{b}_{k} : std_logic;")
    if counters:
        D.append("    -- Counter fields")
        for r, f in counters:
            b = fbase(r, f)
            w = f.width
            D.append(f"    signal c_{b}     : unsigned({w - 1} downto 0);")
            D.append(f"    signal c_sum_{b} : unsigned({w + 1} downto 0);")
            if f.kind == "RW":
                D.append(f"    signal c_wr_{b}  : std_logic_vector(31 downto 0);")
            for k in ("overflow", "underflow"):
                if getattr(f, k):
                    D.append(f"    signal stb_{b}_{k} : std_logic;")
    if wide:
        D.append("    -- Wide / buffered registers")
        for r in wide:
            rn, N, m_w = n(r), r.regwidth, r.mask_of("RW")
            if m_w:
                D.append(f"    signal r_{rn} : std_logic_vector({N - 1} downto 0);")
            if m_w and r.buffer_writes:
                if r.wbuffer_trigger:
                    D.append(f"    signal wb_{rn}  : std_logic_vector({N - 1} downto 0);")
                    D.append(f"    signal wbe_{rn} : std_logic_vector({N // 8 - 1} downto 0);")
                    D.append(f"    signal wbm_{rn} : std_logic_vector({N - 1} downto 0);")
                else:
                    hb = N - 32
                    D.append(f"    signal wb_{rn}  : std_logic_vector({hb - 1} downto 0);")
                    D.append(f"    signal wbe_{rn} : std_logic_vector({hb // 8 - 1} downto 0);")
                    D.append(f"    signal wbm_{rn} : std_logic_vector({hb - 1} downto 0);")
            D.append(f"    signal v_{rn} : std_logic_vector({N - 1} downto 0);")
            if r.buffer_reads:
                rb_hi = N - 1 if r.rbuffer_trigger else N - 33
                D.append(f"    signal rb_{rn} : std_logic_vector({rb_hi} downto 0);")
    if exts:
        D.append("    -- External registers / memory windows")
        for r in exts:
            rn = n(r)
            D.append(f"    signal ext_rp_{rn}   : std_logic;")
            D.append(f"    signal ext_rreq_{rn} : std_logic;")
            D.append(f"    signal ext_rack_{rn} : std_logic;")
            if r.mask_of("RW"):
                D.append(f"    signal ext_wp_{rn}   : std_logic;")
                D.append(f"    signal ext_wreq_{rn} : std_logic;")
                D.append(f"    signal ext_wack_{rn} : std_logic;")
        D.append("    signal ext_rreq  : std_logic;")
        D.append("    signal ext_rack  : std_logic;")
        D.append("    signal ext_rpend : std_logic;")
        D.append("    signal ext_wreq  : std_logic;")
        D.append("    signal ext_wack  : std_logic;")
        D.append("    signal ext_wpend : std_logic;")
        D.append("    signal ext_rturn : std_logic;")
        D.append("    signal ext_rwant : std_logic;")
        D.append("    signal ext_waddr : std_logic;")
        D.append("    signal ext_raddr : std_logic;")

    D.extend(["", "begin", ""])

    # ------------------------------------------------------------ AXI handshake
    B = []
    a = B.append

    a("    ----------------------------------------------------------------------------")
    a("    -- AXI-lite signaling: write")
    a("    ----------------------------------------------------------------------------")
    a("    SKIDBUFFER_WRITE : if OPT_SKIDBUFFER generate")
    a("        signal awskd_valid : std_logic;")
    a("        signal wskd_valid  : std_logic;")
    a("        signal w_in        : std_logic_vector(35 downto 0);")
    a("        signal w_out       : std_logic_vector(35 downto 0);")
    a("    begin")
    a("        axilawskid : entity work.skidbuffer")
    a("            generic map (OPT_LOWPOWER => OPT_LOWPOWER, OPT_OUTREG => false, DW => AW)")
    a("            port map (")
    a("                i_clk   => S_AXI_ACLK,")
    a("                rst_n   => S_AXI_ARESETN,")
    a("                i_valid => S_AXI_AWVALID,")
    a("                o_ready => awready,")
    a("                i_data  => S_AXI_AWADDR(C_AXI_ADDR_WIDTH-1 downto ADDRLSB),")
    a("                o_valid => awskd_valid,")
    a("                i_ready => axil_write_ready,")
    a("                o_data  => awskd_addr")
    a("            );")
    a("")
    a("        w_in <= S_AXI_WDATA & S_AXI_WSTRB;")
    a("        axilwskid : entity work.skidbuffer")
    a("            generic map (OPT_LOWPOWER => OPT_LOWPOWER, OPT_OUTREG => false, DW => 36)")
    a("            port map (")
    a("                i_clk   => S_AXI_ACLK,")
    a("                rst_n   => S_AXI_ARESETN,")
    a("                i_valid => S_AXI_WVALID,")
    a("                o_ready => wready,")
    a("                i_data  => w_in,")
    a("                o_valid => wskd_valid,")
    a("                i_ready => axil_write_ready,")
    a("                o_data  => w_out")
    a("            );")
    a("        wskd_data <= w_out(35 downto 4);")
    a("        wskd_strb <= w_out(3 downto 0);")
    a("")
    if exts:
        a("        axil_write_ready <= awskd_valid and wskd_valid and ((not axil_bvalid) or S_AXI_BREADY)")
        a("                            and (not ext_wpend)")
        a("                            and (not (ext_waddr and (ext_rpend or (ext_rturn and ext_rwant and ext_raddr))));")
    else:
        a("        axil_write_ready <= awskd_valid and wskd_valid and ((not axil_bvalid) or S_AXI_BREADY);")
    a("    end generate SKIDBUFFER_WRITE;")
    a("")
    a("    SIMPLE_WRITES : if not OPT_SKIDBUFFER generate")
    a("        signal axil_awready : std_logic;")
    a("    begin")
    a("        awready_proc : process (S_AXI_ACLK, S_AXI_ARESETN)")
    a("        begin")
    a("            if S_AXI_ARESETN = '0' then")
    a("                axil_awready <= '0';")
    a("            elsif rising_edge(S_AXI_ACLK) then")
    a("                axil_awready <= (not axil_awready)")
    a("                                and (S_AXI_AWVALID and S_AXI_WVALID)")
    if exts:
        a("                                and ((not axil_bvalid) or S_AXI_BREADY)")
        a("                                and (not ext_wpend)")
        a("                                and (not (ext_waddr and (ext_rpend or ext_rreq or (ext_rturn and ext_rwant and ext_raddr))));")
    else:
        a("                                and ((not axil_bvalid) or S_AXI_BREADY);")
    a("            end if;")
    a("        end process awready_proc;")
    a("")
    a("        awready          <= axil_awready;")
    a("        wready           <= axil_awready;")
    a("        awskd_addr       <= S_AXI_AWADDR(C_AXI_ADDR_WIDTH-1 downto ADDRLSB);")
    a("        wskd_data        <= S_AXI_WDATA;")
    a("        wskd_strb        <= S_AXI_WSTRB;")
    a("        axil_write_ready <= axil_awready;")
    a("    end generate SIMPLE_WRITES;")
    a("")
    a("    S_AXI_AWREADY <= awready;")
    a("    S_AXI_WREADY  <= wready;")
    a("")
    a("    bvalid_proc : process (S_AXI_ACLK, S_AXI_ARESETN)")
    a("    begin")
    a("        if S_AXI_ARESETN = '0' then")
    a("            axil_bvalid <= '0';")
    a("        elsif rising_edge(S_AXI_ACLK) then")
    if exts:
        a("            if (axil_write_ready = '1' and ext_wreq = '0') or ext_wack = '1' then")
    else:
        a("            if axil_write_ready = '1' then")
    a("                axil_bvalid <= '1';")
    a("            elsif S_AXI_BREADY = '1' then")
    a("                axil_bvalid <= '0';")
    a("            end if;")
    a("        end if;")
    a("    end process bvalid_proc;")
    a("")
    a("    S_AXI_BVALID <= axil_bvalid;")
    a("    S_AXI_BRESP  <= " + ('axil_bresp;' if spec.has_err else '"00";'))
    a("")
    a("    ----------------------------------------------------------------------------")
    a("    -- AXI-lite signaling: read")
    a("    ----------------------------------------------------------------------------")
    a("    SKIDBUFFER_READ : if OPT_SKIDBUFFER generate")
    a("        signal arskd_valid : std_logic;")
    a("    begin")
    a("        axilarskid : entity work.skidbuffer")
    a("            generic map (OPT_LOWPOWER => OPT_LOWPOWER, OPT_OUTREG => false, DW => AW)")
    a("            port map (")
    a("                i_clk   => S_AXI_ACLK,")
    a("                rst_n   => S_AXI_ARESETN,")
    a("                i_valid => S_AXI_ARVALID,")
    a("                o_ready => arready,")
    a("                i_data  => S_AXI_ARADDR(C_AXI_ADDR_WIDTH-1 downto ADDRLSB),")
    a("                o_valid => arskd_valid,")
    a("                i_ready => axil_read_ready,")
    a("                o_data  => arskd_addr")
    a("            );")
    a("")
    if exts:
        a("        axil_read_ready <= arskd_valid and ((not axil_read_valid) or S_AXI_RREADY)")
        a("                           and (not ext_rpend) and (not (ext_raddr and (ext_wpend or ext_wreq)));")
        a("        ext_rwant       <= arskd_valid and ((not axil_read_valid) or S_AXI_RREADY);")
    else:
        a("        axil_read_ready <= arskd_valid and ((not axil_read_valid) or S_AXI_RREADY);")
    a("    end generate SKIDBUFFER_READ;")
    a("")
    a("    SIMPLE_READS : if not OPT_SKIDBUFFER generate")
    a("    begin")
    a("        arskd_addr      <= S_AXI_ARADDR(C_AXI_ADDR_WIDTH-1 downto ADDRLSB);")
    if exts:
        a("        arready         <= (not axil_read_valid) and (not ext_rpend)")
        a("                           and (not (ext_raddr and (ext_wpend or ext_wreq)))")
        a("                           and (not (ext_raddr and (not ext_rturn) and S_AXI_AWVALID and S_AXI_WVALID")
        a("                                     and ext_waddr and (not awready)")
        a("                                     and ((not axil_bvalid) or S_AXI_BREADY) and (not ext_wpend)));")
        a("        ext_rwant       <= S_AXI_ARVALID and (not axil_read_valid);")
        a("        axil_read_ready <= S_AXI_ARVALID and arready;")
    else:
        a("        arready         <= not axil_read_valid;")
        a("        axil_read_ready <= S_AXI_ARVALID and (not axil_read_valid);")
    a("    end generate SIMPLE_READS;")
    a("")
    a("    S_AXI_ARREADY <= arready;")
    a("")
    a("    rvalid_proc : process (S_AXI_ACLK, S_AXI_ARESETN)")
    a("    begin")
    a("        if S_AXI_ARESETN = '0' then")
    a("            axil_read_valid <= '0';")
    a("        elsif rising_edge(S_AXI_ACLK) then")
    if exts:
        a("            if (axil_read_ready = '1' and ext_rreq = '0') or ext_rack = '1' then")
    else:
        a("            if axil_read_ready = '1' then")
    a("                axil_read_valid <= '1';")
    a("            elsif S_AXI_RREADY = '1' then")
    a("                axil_read_valid <= '0';")
    a("            end if;")
    a("        end if;")
    a("    end process rvalid_proc;")
    a("")
    a("    S_AXI_RVALID <= axil_read_valid;")
    a("    S_AXI_RDATA  <= axil_read_data;")
    a("    S_AXI_RRESP  <= " + ('axil_rresp;' if spec.has_err else '"00";'))
    a("")

    # ------------------------------------------------------------ register helpers
    a("    ----------------------------------------------------------------------------")
    a("    -- AXI-lite register logic")
    a("    ----------------------------------------------------------------------------")
    if uses_ar_idx:
        a("    ar_idx <= arskd_addr(REG_AW-1 downto 0);")
    if uses_aw_idx:
        a("    aw_idx <= awskd_addr(REG_AW-1 downto 0);")
    if uses_wskd_strobed:
        a("    wskd_strobed  <= apply_wstrb(C_ZERO_WORD, wskd_data, wskd_strb);")
    if uses_wskd_nstrobed:
        a("    wskd_nstrobed <= apply_wstrb(C_ZERO_WORD, not wskd_data, wskd_strb);")
    a("")

    def idx_lit(r: RegSpec, k: int = 0) -> str:
        return _vhdl_slv_lit(aw, r.index + k)

    def cur_sig_and_bit(r: RegSpec, f: FieldSpec):
        """Return (signal_name_for_sensitivity, bit_expr) for a 1-bit enable field."""
        b = fbase(r, f)
        if f.kind == "RW":
            sig = f"r_{n(r)}"
            return sig, f"{sig}({f.lsb})"
        if f.kind in STORED_KINDS:
            sig = f"s_{n(r)}"
            return sig, f"{sig}({f.lsb})"
        sig = f"s2_{b}" if f.sync else f"i_{b}"
        return sig, sig

    def sw_en_cond(r: RegSpec, f: FieldSpec):
        """Return (sensitivity_sigs, cond_str_when_bus_may_write) or ([], None)."""
        ref = f.swwe or f.swwel
        if not ref:
            return [], None
        if ref == "true":
            sig = f"i_{fbase(r, f)}_{'swwe' if f.swwe else 'swwel'}"
            expr = sig
        else:
            sig, expr = cur_sig_and_bit(*spec.ref_field(r, ref))
        val = "'1'" if f.swwe else "'0'"
        return [sig], f"{expr} = {val}"

    def sw_blk_cond(r: RegSpec, f: FieldSpec):
        """Return (sensitivity_sigs, cond_str_when_bus_write_is_blocked)."""
        ref = f.swwe or f.swwel
        if not ref:
            return [], None
        if ref == "true":
            sig = f"i_{fbase(r, f)}_{'swwe' if f.swwe else 'swwel'}"
            expr = sig
        else:
            sig, expr = cur_sig_and_bit(*spec.ref_field(r, ref))
        val = "'0'" if f.swwe else "'1'"
        return [sig], f"{expr} = {val}"

    def write_expr_vhdl(x: str, mrw=0, m1s=0, m1c=0, m1t=0) -> str:
        e = x
        if mrw:
            mrw_h = _vhdl_hex32(mrw)
            e = f"((apply_wstrb({x}, wskd_data, wskd_strb) and {mrw_h}) or ({x} and (not {mrw_h})))"
        if m1s:
            e = f"({e} or (wskd_strobed and {_vhdl_hex32(m1s)}))"
        if m1c:
            e = f"({e} and (not (wskd_strobed and {_vhdl_hex32(m1c)})))"
        if m1t:
            e = f"({e} xor (wskd_strobed and {_vhdl_hex32(m1t)}))"
        return e

    def alias_expr_vhdl(x: str, al: RegSpec, mask: int) -> str:
        return write_expr_vhdl(
            x,
            al.alias_mask("RW") & mask,
            al.alias_mask("W1S") & mask,
            al.alias_mask("W1C") & mask,
            al.alias_mask("W1T") & mask,
        )

    def gated_expr(r: RegSpec, new: str, old: str) -> str:
        if r not in gated:
            return new
        return f"(({new} and (not swb_{n(r)})) or ({old} and swb_{n(r)}))"

    def gm_vhdl(r: RegSpec) -> str:
        return f" and (not swb_{n(r)})" if r in gated else ""

    # Gated write-block masks
    if gated:
        a("    -- Bus write enables (swwe / swwel): swb_<reg> is '1' on blocked bits")
        for r in gated:
            sens = []
            checks = []
            for f in sorted(r.fields, key=lambda f: f.lsb):
                if f.swwe or f.swwel:
                    sigs, cond = sw_blk_cond(r, f)
                    sens.extend(sigs)
                    checks.append((f, cond))
            sens_list = ", ".join(_dedup(sens))
            a(f"    swb_{n(r)}_proc : process ({sens_list})")
            a("    begin")
            a(f"        swb_{n(r)} <= (others => '0');")
            for f, cond in checks:
                a(f"        if {cond} then")
                if f.width == 1:
                    a(f"            swb_{n(r)}({f.lsb}) <= '1';")
                else:
                    a(f"            swb_{n(r)}({f.msb} downto {f.lsb}) <= (others => '1');")
                a("        end if;")
            a(f"    end process swb_{n(r)}_proc;")
        a("")

    # RW fields
    if rw:
        a("    -- RW fields: one 32-bit register per register, written with apply_wstrb()")
        for r in rw:
            a(f"    wskd_r_{n(r)} <= apply_wstrb(r_{n(r)}, wskd_data, wskd_strb);")
        a("")
        for r in rw_plain:
            m_rw = r.mask_of("RW")
            rst_rw = r.reset_value & m_rw
            m_hex = _vhdl_hex32(m_rw)
            a(f"    r_{n(r)}_proc : process (S_AXI_ACLK, S_AXI_ARESETN)")
            a("    begin")
            a("        if S_AXI_ARESETN = '0' then")
            a(f"            r_{n(r)} <= {_vhdl_hex32(rst_rw)};")
            a("        elsif rising_edge(S_AXI_ACLK) then")
            a("            if axil_write_ready = '1' then")
            a("                case aw_idx is")
            a(f"                    when {idx_lit(r)} =>")
            a(f"                        r_{n(r)} <= {gated_expr(r, f'wskd_r_{n(r)}', f'r_{n(r)}')} and {m_hex};")
            for al in alias_writes(r, m_rw):
                al_e = alias_expr_vhdl(f"r_{n(r)}", al, m_rw)
                a(f"                    when {idx_lit(al)} => -- alias {al.name}")
                a(f"                        r_{n(r)} <= {gated_expr(r, al_e, f'r_{n(r)}')} and {m_hex};")
            a("                    when others =>")
            a("                        null;")
            a("                end case;")
            a("            end if;")
            a("        end if;")
            a(f"    end process r_{n(r)}_proc;")
        if rw_plain:
            a("")

    def emit_next_proc(r: RegSpec, sig_cur: str, sig_next: str, kinds, own_sw_expr: str):
        """Emit combinational next-state process for registers with hw_fields and/or STORED_KINDS."""
        m_k = r.mask_of(*kinds)
        hwfs = hw_fields(r, kinds)
        als = alias_writes(r, m_k)

        sens = [sig_cur, "axil_write_ready", "aw_idx"]
        if own_sw_expr.startswith("wskd_r_"):
            sens.append(f"wskd_r_{n(r)}")
        else:
            if r.mask_of("RS"):
                sens.extend(["wskd_data", "wskd_strb"])
            if r.mask_of("W1S", "W1T"):
                sens.append("wskd_strobed")
        for al in als:
            if al.alias_mask("RW") & m_k:
                sens.extend(["wskd_data", "wskd_strb"])
            if al.alias_mask("W1S", "W1C", "W1T") & m_k:
                sens.append("wskd_strobed")
        if r in gated:
            sens.append(f"swb_{n(r)}")
        for f in hwfs:
            b = fbase(r, f)
            if f.we:
                sens.extend([f"i_{b}_we", f"i_{b}"])
            if f.hwset:
                sens.append(f"i_{b}_hwset")
            if f.hwclr:
                sens.append(f"i_{b}_hwclr")

        a(f"    {sig_next}_proc : process ({', '.join(_dedup(sens))})")
        a("        variable hw_val   : std_logic_vector(31 downto 0);")
        a("        variable sw_val   : std_logic_vector(31 downto 0);")
        a("        variable next_val : std_logic_vector(31 downto 0);")
        a("    begin")
        a(f"        hw_val := {sig_cur};")
        for f in hwfs:
            b = fbase(r, f)
            branches = []
            if f.we:
                branches.append((f"i_{b}_we = '1'", f"i_{b}"))
            if f.hwset:
                branches.append((f"i_{b}_hwset = '1'", "'1'" if f.width == 1 else "(others => '1')"))
            if f.hwclr:
                branches.append((f"i_{b}_hwclr = '1'", "'0'" if f.width == 1 else "(others => '0')"))
            for bi, (bcond, bval) in enumerate(branches):
                kw = "if" if bi == 0 else "elsif"
                a(f"        {kw} {bcond} then")
                a(f"            {_vhdl_slice('hw_val', f)} := {bval};")
            a("        end if;")
        a("        next_val := hw_val;")
        a("        if axil_write_ready = '1' then")
        a("            case aw_idx is")
        a(f"                when {idx_lit(r)} =>")
        a(f"                    sw_val := {own_sw_expr};")
        a(f"                    next_val := {gated_expr(r, 'sw_val', 'hw_val')};")
        for al in als:
            wm = al.alias_mask("RW", "W1S", "W1C", "W1T") & m_k
            wm_h = _vhdl_hex32(wm)
            al_e = alias_expr_vhdl(sig_cur, al, m_k)
            a(f"                when {idx_lit(al)} => -- alias {al.name}")
            if hwfs:
                a(f"                    sw_val := ({al_e} and {wm_h}) or (hw_val and (not {wm_h}));")
            else:
                a(f"                    sw_val := {al_e};")
            a(f"                    next_val := {gated_expr(r, 'sw_val', 'hw_val')};")
        a("                when others =>")
        a("                    null;")
        a("            end case;")
        a("        end if;")
        a(f"        {sig_next} <= next_val and {_vhdl_hex32(m_k)};")
        a(f"    end process {sig_next}_proc;")

    if rw_hw:
        a("    -- RW registers with IP writes (we > hwset > hwclr); bus write wins in the same clock")
        for r in rw_hw:
            m_rw = r.mask_of("RW")
            rst_rw = r.reset_value & m_rw
            emit_next_proc(r, f"r_{n(r)}", f"r_next_{n(r)}", ("RW",), f"wskd_r_{n(r)}")
            a(f"    r_{n(r)}_proc : process (S_AXI_ACLK, S_AXI_ARESETN)")
            a("    begin")
            a("        if S_AXI_ARESETN = '0' then")
            a(f"            r_{n(r)} <= {_vhdl_hex32(rst_rw)};")
            a("        elsif rising_edge(S_AXI_ACLK) then")
            a(f"            r_{n(r)} <= r_next_{n(r)};")
            a("        end if;")
            a(f"    end process r_{n(r)}_proc;")
        a("")

    # PULSE fields
    if pulse:
        a("    -- PULSE fields: writing 1 generates a one-clock pulse")
        for r in pulse:
            m_pu = r.mask_of("PULSE")
            a(f"    p_{n(r)}_proc : process (S_AXI_ACLK, S_AXI_ARESETN)")
            a("    begin")
            a("        if S_AXI_ARESETN = '0' then")
            a(f"            p_{n(r)} <= (others => '0');")
            a("        elsif rising_edge(S_AXI_ACLK) then")
            a(f"            if axil_write_ready = '1' and aw_idx = {idx_lit(r)} then")
            a(f"                p_{n(r)} <= wskd_strobed and {_vhdl_hex32(m_pu)};")
            a("            else")
            a(f"                p_{n(r)} <= (others => '0');")
            a("            end if;")
            a("        end if;")
            a(f"    end process p_{n(r)}_proc;")
        a("")

    # Edge-detect flag inputs
    if edges:
        a("    -- Edge-detect flag inputs (posedge / negedge / bothedge)")
        for r, f in edges:
            b = fbase(r, f)
            a(f"    e_{b}_proc : process (S_AXI_ACLK, S_AXI_ARESETN)")
            a("    begin")
            a("        if S_AXI_ARESETN = '0' then")
            a(f"            e_{b} <= {_vhdl_zero(f.width)};")
            a("        elsif rising_edge(S_AXI_ACLK) then")
            a(f"            e_{b} <= i_{b};")
            a("        end if;")
            a(f"    end process e_{b}_proc;")
        a("")

    def flag_src_vhdl(r: RegSpec, f: FieldSpec) -> str:
        b = fbase(r, f)
        return {
            "": f"i_{b}",
            "posedge": f"(i_{b} and (not e_{b}))",
            "negedge": f"((not i_{b}) and e_{b})",
            "bothedge": f"(i_{b} xor e_{b})",
        }[f.intr_type]

    # W1C flags
    if w1c:
        a("    -- W1C flags: set by IP input, cleared by writing 1 (set wins)")
        for r in w1c:
            src = {f.name: flag_src_vhdl(r, f) for f in r.fields if f.kind == "W1C"}
            a(f"    w1c_set_{n(r)} <= {_vhdl_concat_kind(r, src)};")
        for r in w1c:
            m_w1c = r.mask_of("W1C")
            a(f"    f_{n(r)}_proc : process (S_AXI_ACLK, S_AXI_ARESETN)")
            a("    begin")
            a("        if S_AXI_ARESETN = '0' then")
            a(f"            f_{n(r)} <= (others => '0');")
            a("        elsif rising_edge(S_AXI_ACLK) then")
            a(f"            if axil_write_ready = '1' and aw_idx = {idx_lit(r)} then")
            a(
                f"                f_{n(r)} <= (f_{n(r)} and (not (wskd_strobed and "
                f"{_vhdl_hex32(m_w1c)}{gm_vhdl(r)}))) or w1c_set_{n(r)};"
            )
            a("            else")
            a(f"                f_{n(r)} <= f_{n(r)} or w1c_set_{n(r)};")
            a("            end if;")
            a("        end if;")
            a(f"    end process f_{n(r)}_proc;")
        a("")

    # W1S / W1T / RS fields
    if stored:
        a("    -- W1S / W1T / RS fields (RS set to all ones on read, read wins over write)")
        for r in stored:
            m_st = r.mask_of(*STORED_KINDS)
            rst_st = r.reset_value & m_st
            own_sw = write_expr_vhdl(
                f"s_{n(r)}",
                r.mask_of("RS"),
                r.mask_of("W1S"),
                0,
                r.mask_of("W1T"),
            )
            emit_next_proc(r, f"s_{n(r)}", f"s_next_{n(r)}", STORED_KINDS, own_sw)
            a(f"    s_{n(r)}_proc : process (S_AXI_ACLK, S_AXI_ARESETN)")
            a("    begin")
            a("        if S_AXI_ARESETN = '0' then")
            a(f"            s_{n(r)} <= {_vhdl_hex32(rst_st)};")
            a("        elsif rising_edge(S_AXI_ACLK) then")
            rs_m = r.mask_of("RS")
            if rs_m:
                a(f"            if axil_read_ready = '1' and ar_idx = {idx_lit(r)} then")
                a(
                    f"                s_{n(r)} <= (s_next_{n(r)} or {_vhdl_hex32(rs_m)}) "
                    f"and {_vhdl_hex32(m_st)};"
                )
                a("            else")
                a(f"                s_{n(r)} <= s_next_{n(r)};")
                a("            end if;")
            else:
                a(f"            s_{n(r)} <= s_next_{n(r)};")
            a("        end if;")
            a(f"    end process s_{n(r)}_proc;")
        a("")

    # W0C / RC flags
    if sticky:
        a("    -- W0C / RC flags: set by IP input, cleared by writing 0 (W0C) or reading (RC); set wins")
        for r in sticky:
            src = {f.name: flag_src_vhdl(r, f) for f in r.fields if f.kind in STICKY_KINDS}
            a(f"    k_set_{n(r)} <= {_vhdl_concat_kind(r, src)};")
        for r in sticky:
            w0c_m = r.mask_of("W0C")
            rc_m = r.mask_of("RC")
            a(f"    k_{n(r)}_proc : process (S_AXI_ACLK, S_AXI_ARESETN)")
            a("        variable clr_v : std_logic_vector(31 downto 0);")
            a("    begin")
            a("        if S_AXI_ARESETN = '0' then")
            a(f"            k_{n(r)} <= (others => '0');")
            a("        elsif rising_edge(S_AXI_ACLK) then")
            a("            clr_v := (others => '0');")
            if w0c_m:
                a(f"            if axil_write_ready = '1' and aw_idx = {idx_lit(r)} then")
                a(
                    f"                clr_v := clr_v or (wskd_nstrobed and "
                    f"{_vhdl_hex32(w0c_m)}{gm_vhdl(r)});"
                )
                a("            end if;")
            if rc_m:
                a(f"            if axil_read_ready = '1' and ar_idx = {idx_lit(r)} then")
                a(f"                clr_v := clr_v or {_vhdl_hex32(rc_m)};")
                a("            end if;")
            a(f"            k_{n(r)} <= (k_{n(r)} and (not clr_v)) or k_set_{n(r)};")
            a("        end if;")
            a(f"    end process k_{n(r)}_proc;")
        a("")

    # Counter fields
    if counters:
        a("    -- Counter fields: bus access has precedence over incr/decr")
        for r, f in counters:
            b = fbase(r, f)
            w = f.width
            c_slv = f"c_{b}(0)" if w == 1 else f"std_logic_vector(c_{b})"
            sens = [f"c_{b}"]
            if f.counts_up:
                sens.append(f"i_{b}_incr")
            if f.counts_down:
                sens.append(f"i_{b}_decr")
            a(f"    c_sum_{b}_proc : process ({', '.join(sens)})")
            a(f"        variable sum_v : unsigned({w + 1} downto 0);")
            a("    begin")
            a(f'        sum_v := unsigned\'("00") & c_{b};')
            if f.counts_up:
                a(f"        if i_{b}_incr = '1' then")
                a(f"            sum_v := sum_v + unsigned'({_vhdl_slv_lit(w + 2, f.incr_step)});")
                a("        end if;")
            if f.counts_down:
                a(f"        if i_{b}_decr = '1' then")
                a(f"            sum_v := sum_v - unsigned'({_vhdl_slv_lit(w + 2, f.decrvalue)});")
                a("        end if;")
            a(f"        c_sum_{b} <= sum_v;")
            a(f"    end process c_sum_{b}_proc;")
            if f.kind == "RW":
                a(f"    c_wr_{b} <= apply_wstrb({_vhdl_concat_kind(r, {f.name: c_slv})}, wskd_data, wskd_strb);")
            sw_cond = (
                f"axil_write_ready = '1' and aw_idx = {idx_lit(r)}"
                if f.kind == "RW"
                else f"axil_read_ready = '1' and ar_idx = {idx_lit(r)}"
            )
            a(f"    c_{b}_proc : process (S_AXI_ACLK, S_AXI_ARESETN)")
            a("    begin")
            a("        if S_AXI_ARESETN = '0' then")
            a(f"            c_{b} <= unsigned'({_vhdl_slv_lit(w, f.reset)});")
            a("        elsif rising_edge(S_AXI_ACLK) then")
            a(f"            if {sw_cond} then")
            if f.kind == "RW":
                a(f"                c_{b} <= unsigned(c_wr_{b}({f.msb} downto {f.lsb}));")
            else:
                a(f"                c_{b} <= (others => '0');")
            if f.counts_down and f.decrsaturate:
                a(f"            elsif c_sum_{b}({w + 1}) = '1' then")
                a(f"                c_{b} <= (others => '0');")
            if f.counts_up and f.incrsaturate:
                a(f"            elsif c_sum_{b}({w}) = '1' then")
                a(f"                c_{b} <= (others => '1');")
            a("            else")
            a(f"                c_{b} <= c_sum_{b}({w - 1} downto 0);")
            a("            end if;")
            a("        end if;")
            a(f"    end process c_{b}_proc;")
            for k, cond in (
                ("overflow", f"c_sum_{b}({w + 1}) = '0' and c_sum_{b}({w}) = '1'"),
                ("underflow", f"c_sum_{b}({w + 1}) = '1'"),
            ):
                if getattr(f, k):
                    a(f"    stb_{b}_{k}_proc : process (S_AXI_ACLK, S_AXI_ARESETN)")
                    a("    begin")
                    a("        if S_AXI_ARESETN = '0' then")
                    a(f"            stb_{b}_{k} <= '0';")
                    a("        elsif rising_edge(S_AXI_ACLK) then")
                    a(f"            if (not ({sw_cond})) and {cond} then")
                    a(f"                stb_{b}_{k} <= '1';")
                    a("            else")
                    a(f"                stb_{b}_{k} <= '0';")
                    a("            end if;")
                    a("        end if;")
                    a(f"    end process stb_{b}_{k}_proc;")
                    a(f"    o_{b}_{k} <= stb_{b}_{k};")
            if f.incrthreshold is not None:
                a(
                    f"    o_{b}_incrthreshold <= '1' when c_{b} >= "
                    f"unsigned'({_vhdl_slv_lit(w, f.incrthreshold)}) else '0';"
                )
            if f.decrthreshold is not None:
                a(
                    f"    o_{b}_decrthreshold <= '1' when c_{b} <= "
                    f"unsigned'({_vhdl_slv_lit(w, f.decrthreshold)}) else '0';"
                )
        a("")

    # 2-FF RO synchronizers
    if syncs:
        a("    -- RO inputs with a 2-FF synchronizer (async reset per RST-07/RST-09)")
        for r, f in syncs:
            b = fbase(r, f)
            z = _vhdl_zero(f.width)
            a(f"    sync_{b}_proc : process (S_AXI_ACLK, S_AXI_ARESETN)")
            a("    begin")
            a("        if S_AXI_ARESETN = '0' then")
            a(f"            s1_{b} <= {z};")
            a(f"            s2_{b} <= {z};")
            a("        elsif rising_edge(S_AXI_ACLK) then")
            a(f"            s1_{b} <= i_{b};")
            a(f"            s2_{b} <= s1_{b};")
            a("        end if;")
            a(f"    end process sync_{b}_proc;")
        a("")

    # Access strobes
    if strobes:
        a("    -- Access strobes: one clock after the bus access")
        for r, k in strobes:
            a(f"    stb_{n(r)}_{k}_proc : process (S_AXI_ACLK, S_AXI_ARESETN)")
            a("    begin")
            a("        if S_AXI_ARESETN = '0' then")
            a(f"            stb_{n(r)}_{k} <= '0';")
            a("        elsif rising_edge(S_AXI_ACLK) then")
            if k == "wr":
                cond = f"axil_write_ready = '1' and aw_idx = {idx_lit(r)}"
            else:
                cond = f"axil_read_ready = '1' and ar_idx = {idx_lit(r)}"
            a(f"            if {cond} then")
            a(f"                stb_{n(r)}_{k} <= '1';")
            a("            else")
            a(f"                stb_{n(r)}_{k} <= '0';")
            a("            end if;")
            a("        end if;")
            a(f"    end process stb_{n(r)}_{k}_proc;")
            a(f"    o_{n(r)}_{k} <= stb_{n(r)}_{k};")
        a("")

    def lanes_cond(f: FieldSpec) -> str:
        lo, hi = f.lsb // 8, f.msb // 8
        if lo == hi:
            return f"wskd_strb({lo}) = '1'"
        return "(" + " or ".join(f"wskd_strb({k}) = '1'" for k in range(lo, hi + 1)) + ")"

    def field_access_cond(r: RegSpec, f: FieldSpec, k: str) -> str:
        c = []
        _, en_c = sw_en_cond(r, f)
        en = f" and {en_c}" if en_c else ""
        if f.kind not in ("RO", "RC"):
            c.append(f"(axil_write_ready = '1' and aw_idx = {idx_lit(r)} and {lanes_cond(f)}{en})")
        for al in aliases:
            if spec.primary(al) is r:
                af = next((x for x in al.fields if x.name.upper() == f.name.upper()), None)
                if af is not None and af.kind != "RO":
                    c.append(f"(axil_write_ready = '1' and aw_idx = {idx_lit(al)} and {lanes_cond(f)}{en})")
        if k == "swacc" or f.kind in READ_SIDE_EFFECT_KINDS:
            c.append(f"(axil_read_ready = '1' and ar_idx = {idx_lit(r)})")
        if k == "swacc":
            for al in aliases:
                if spec.primary(al) is r and any(g.name.upper() == f.name.upper() for g in al.fields):
                    c.append(f"(axil_read_ready = '1' and ar_idx = {idx_lit(al)})")
        return " or ".join(c)

    if fstrobes:
        a("    -- Field strobes (swmod / swacc): one clock after the bus access")
        for r, f, k in fstrobes:
            b = fbase(r, f)
            a(f"    stb_{b}_{k}_proc : process (S_AXI_ACLK, S_AXI_ARESETN)")
            a("    begin")
            a("        if S_AXI_ARESETN = '0' then")
            a(f"            stb_{b}_{k} <= '0';")
            a("        elsif rising_edge(S_AXI_ACLK) then")
            a(f"            if {field_access_cond(r, f, k)} then")
            a(f"                stb_{b}_{k} <= '1';")
            a("            else")
            a(f"                stb_{b}_{k} <= '0';")
            a("            end if;")
            a("        end if;")
            a(f"    end process stb_{b}_{k}_proc;")
            a(f"    o_{b}_{k} <= stb_{b}_{k};")
        a("")

    # Wide / buffered registers and buffer triggers
    def trig_cond(r: RegSpec, which: str):
        t = getattr(r, which + "buffer_trigger")
        if not t:
            return None
        if t == "true":
            return f"i_{n(r)}_{which}buffer_trigger = '1'"
        tg = spec.trigger_reg(r, t)
        if tg is not None:
            return (
                f"(axil_write_ready = '1' and aw_idx = {idx_lit(tg, tg.words - 1)})"
                if which == "w"
                else f"(axil_read_ready = '1' and ar_idx = {idx_lit(tg)})"
            )
        fr, ff = spec.ref_field(r, t)
        return f"p_{n(fr)}({ff.lsb}) = '1'" if ff.kind == "PULSE" else f"{cur_sig_and_bit(fr, ff)[1]} = '1'"

    if wide:
        a("    -- Wide / buffered registers (regwidth > 32, buffer_writes, buffer_reads)")
        for r in wide:
            rn, N, W = n(r), r.regwidth, r.words
            m_w = r.mask_of("RW")
            rst_w = r.reset_value & m_w
            wtrig = trig_cond(r, "w") if r.buffer_writes else None
            rtrig = trig_cond(r, "r") if r.buffer_reads else None
            if m_w and r.buffer_writes and wtrig:
                a(f"    wbm_{rn} <= expand_be(wbe_{rn});")
                a(f"    wb_{rn}_proc : process (S_AXI_ACLK, S_AXI_ARESETN)")
                a("    begin")
                a("        if S_AXI_ARESETN = '0' then")
                a(f"            wb_{rn}  <= (others => '0');")
                a(f"            wbe_{rn} <= (others => '0');")
                a("        elsif rising_edge(S_AXI_ACLK) then")
                a(f"            if {wtrig} then")
                a(f"                wbe_{rn} <= (others => '0');")
                a("            end if;")
                a("            if axil_write_ready = '1' then")
                a("                case aw_idx is")
                for k in range(W):
                    lo = 32 * k
                    a(f"                    when {idx_lit(r, k)} =>")
                    a(
                        f"                        wb_{rn}({lo + 31} downto {lo}) <= "
                        f"apply_wstrb(wb_{rn}({lo + 31} downto {lo}), wskd_data, wskd_strb);"
                    )
                    a(f"                        if {wtrig} then")
                    a(f"                            wbe_{rn}({4 * k + 3} downto {4 * k}) <= wskd_strb;")
                    a("                        else")
                    a(
                        f"                            wbe_{rn}({4 * k + 3} downto {4 * k}) <= "
                        f"wbe_{rn}({4 * k + 3} downto {4 * k}) or wskd_strb;"
                    )
                    a("                        end if;")
                a("                    when others =>")
                a("                        null;")
                a("                end case;")
                a("            end if;")
                a("        end if;")
                a(f"    end process wb_{rn}_proc;")
                a(f"    r_{rn}_proc : process (S_AXI_ACLK, S_AXI_ARESETN)")
                a("    begin")
                a("        if S_AXI_ARESETN = '0' then")
                a(f"            r_{rn} <= {_vhdl_slv_lit(N, rst_w)};")
                a("        elsif rising_edge(S_AXI_ACLK) then")
                a(f"            if {wtrig} then")
                a(
                    f"                r_{rn} <= ((wb_{rn} and wbm_{rn}) or (r_{rn} and (not wbm_{rn}))) "
                    f"and {_vhdl_slv_lit(N, m_w)};"
                )
                a("            end if;")
                a("        end if;")
                a(f"    end process r_{rn}_proc;")
            elif m_w and r.buffer_writes:
                hb = N - 32
                a(f"    wbm_{rn} <= expand_be(wbe_{rn});")
                a(f"    wb_{rn}_proc : process (S_AXI_ACLK, S_AXI_ARESETN)")
                a("    begin")
                a("        if S_AXI_ARESETN = '0' then")
                a(f"            wb_{rn}  <= (others => '0');")
                a(f"            wbe_{rn} <= (others => '0');")
                a("        elsif rising_edge(S_AXI_ACLK) then")
                a("            if axil_write_ready = '1' then")
                a("                case aw_idx is")
                for k in range(W - 1):
                    lo = 32 * k
                    a(f"                    when {idx_lit(r, k)} =>")
                    a(
                        f"                        wb_{rn}({lo + 31} downto {lo}) <= "
                        f"apply_wstrb(wb_{rn}({lo + 31} downto {lo}), wskd_data, wskd_strb);"
                    )
                    a(
                        f"                        wbe_{rn}({4 * k + 3} downto {4 * k}) <= "
                        f"wbe_{rn}({4 * k + 3} downto {4 * k}) or wskd_strb;"
                    )
                a(f"                    when {idx_lit(r, W - 1)} =>")
                a(f"                        wbe_{rn} <= (others => '0');")
                a("                    when others =>")
                a("                        null;")
                a("                end case;")
                a("            end if;")
                a("        end if;")
                a(f"    end process wb_{rn}_proc;")
                a(f"    r_{rn}_proc : process (S_AXI_ACLK, S_AXI_ARESETN)")
                a("    begin")
                a("        if S_AXI_ARESETN = '0' then")
                a(f"            r_{rn} <= {_vhdl_slv_lit(N, rst_w)};")
                a("        elsif rising_edge(S_AXI_ACLK) then")
                a(f"            if axil_write_ready = '1' and aw_idx = {idx_lit(r, W - 1)} then")
                a(
                    f"                r_{rn} <= (apply_wstrb(r_{rn}({N - 1} downto {N - 32}), wskd_data, wskd_strb) & "
                    f"((wb_{rn} and wbm_{rn}) or (r_{rn}({hb - 1} downto 0) and (not wbm_{rn})))) "
                    f"and {_vhdl_slv_lit(N, m_w)};"
                )
                a("            end if;")
                a("        end if;")
                a(f"    end process r_{rn}_proc;")
            elif m_w:
                a(f"    r_{rn}_proc : process (S_AXI_ACLK, S_AXI_ARESETN)")
                a("    begin")
                a("        if S_AXI_ARESETN = '0' then")
                a(f"            r_{rn} <= {_vhdl_slv_lit(N, rst_w)};")
                a("        elsif rising_edge(S_AXI_ACLK) then")
                a("            if axil_write_ready = '1' then")
                a("                case aw_idx is")
                for k in range(W):
                    mk = (m_w >> (32 * k)) & 0xFFFFFFFF
                    if mk:
                        lo = 32 * k
                        a(f"                    when {idx_lit(r, k)} =>")
                        a(
                            f"                        r_{rn}({lo + 31} downto {lo}) <= "
                            f"apply_wstrb(r_{rn}({lo + 31} downto {lo}), wskd_data, wskd_strb) "
                            f"and {_vhdl_hex32(mk)};"
                        )
                a("                    when others =>")
                a("                        null;")
                a("                end case;")
                a("            end if;")
                a("        end if;")
                a(f"    end process r_{rn}_proc;")
            for f in sorted(r.fields, key=lambda f: f.lsb):
                if f.kind == "RW":
                    a(f"    o_{fbase(r, f)} <= {_vhdl_slice(f'r_{rn}', f)};")
            a(f"    v_{rn} <= {_vhdl_concat(r, read_val, N)};")
            if r.buffer_reads and rtrig:
                a(f"    rb_{rn}_proc : process (S_AXI_ACLK, S_AXI_ARESETN)")
                a("    begin")
                a("        if S_AXI_ARESETN = '0' then")
                a(f"            rb_{rn} <= (others => '0');")
                a("        elsif rising_edge(S_AXI_ACLK) then")
                a(f"            if {rtrig} then")
                a(f"                rb_{rn} <= v_{rn};")
                a("            end if;")
                a("        end if;")
                a(f"    end process rb_{rn}_proc;")
            elif r.buffer_reads:
                a(f"    rb_{rn}_proc : process (S_AXI_ACLK, S_AXI_ARESETN)")
                a("    begin")
                a("        if S_AXI_ARESETN = '0' then")
                a(f"            rb_{rn} <= (others => '0');")
                a("        elsif rising_edge(S_AXI_ACLK) then")
                a(f"            if axil_read_ready = '1' and ar_idx = {idx_lit(r)} then")
                a(f"                rb_{rn} <= v_{rn}({N - 1} downto 32);")
                a("            end if;")
                a("        end if;")
                a(f"    end process rb_{rn}_proc;")
        a("")

    # External registers and memory windows
    if exts:
        a("    -- External registers / memory windows: one access at a time, ended by IP ack")
        for r in exts:
            rn = n(r)
            rhit = _hit_vhdl(r, "ar_idx", aw)
            a(f"    ext_rreq_{rn} <= axil_read_ready" + (f" when {rhit} else '0';" if rhit else ";"))
            a(f"    ext_rack_{rn} <= i_{rn}_rd_ack and (ext_rreq_{rn} or ext_rp_{rn});")
            if r.mask_of("RW"):
                whit = _hit_vhdl(r, "aw_idx", aw)
                a(f"    ext_wreq_{rn} <= axil_write_ready" + (f" when {whit} else '0';" if whit else ";"))
                a(f"    ext_wack_{rn} <= i_{rn}_wr_ack and (ext_wreq_{rn} or ext_wp_{rn});")
        a("    ext_rreq  <= " + " or ".join(f"ext_rreq_{n(r)}" for r in exts) + ";")
        a("    ext_rack  <= " + " or ".join(f"ext_rack_{n(r)}" for r in exts) + ";")
        a("    ext_rpend <= " + " or ".join(f"ext_rp_{n(r)}" for r in exts) + ";")
        a("    ext_wreq  <= " + (" or ".join(f"ext_wreq_{n(r)}" for r in ext_w) if ext_w else "'0'") + ";")
        a("    ext_wack  <= " + (" or ".join(f"ext_wack_{n(r)}" for r in ext_w) if ext_w else "'0'") + ";")
        a("    ext_wpend <= " + (" or ".join(f"ext_wp_{n(r)}" for r in ext_w) if ext_w else "'0'") + ";")
        if ext_w:
            whits = [_hit_vhdl(r, "aw_idx", aw) for r in ext_w]
            if any(h is None for h in whits):
                a("    ext_waddr <= '1';")
            else:
                a("    ext_waddr <= '1' when (" + " or ".join(f"({h})" for h in whits) + ") else '0';")
        else:
            a("    ext_waddr <= '0';")
        rhits = [_hit_vhdl(r, "ar_idx", aw) for r in exts]
        if any(h is None for h in rhits):
            a("    ext_raddr <= '1';")
        else:
            a("    ext_raddr <= '1' when (" + " or ".join(f"({h})" for h in rhits) + ") else '0';")
        a("")
        a("    ext_rturn_proc : process (S_AXI_ACLK, S_AXI_ARESETN)")
        a("    begin")
        a("        if S_AXI_ARESETN = '0' then")
        a("            ext_rturn <= '0';")
        a("        elsif rising_edge(S_AXI_ACLK) then")
        a("            if ext_wreq = '1' then")
        a("                ext_rturn <= '1';")
        a("            elsif ext_rreq = '1' then")
        a("                ext_rturn <= '0';")
        a("            end if;")
        a("        end if;")
        a("    end process ext_rturn_proc;")
        for r in exts:
            rn = n(r)
            wr_m = r.mask_of("RW")
            a(f"    ext_rp_{rn}_proc : process (S_AXI_ACLK, S_AXI_ARESETN)")
            a("    begin")
            a("        if S_AXI_ARESETN = '0' then")
            a(f"            ext_rp_{rn} <= '0';")
            a("        elsif rising_edge(S_AXI_ACLK) then")
            a(f"            if ext_rreq_{rn} = '1' and i_{rn}_rd_ack = '0' then")
            a(f"                ext_rp_{rn} <= '1';")
            a(f"            elsif i_{rn}_rd_ack = '1' then")
            a(f"                ext_rp_{rn} <= '0';")
            a("            end if;")
            a("        end if;")
            a(f"    end process ext_rp_{rn}_proc;")
            if wr_m:
                a(f"    ext_wp_{rn}_proc : process (S_AXI_ACLK, S_AXI_ARESETN)")
                a("    begin")
                a("        if S_AXI_ARESETN = '0' then")
                a(f"            ext_wp_{rn} <= '0';")
                a("        elsif rising_edge(S_AXI_ACLK) then")
                a(f"            if ext_wreq_{rn} = '1' and i_{rn}_wr_ack = '0' then")
                a(f"                ext_wp_{rn} <= '1';")
                a(f"            elsif i_{rn}_wr_ack = '1' then")
                a(f"                ext_wp_{rn} <= '0';")
                a("            end if;")
                a("        end if;")
                a(f"    end process ext_wp_{rn}_proc;")
            a(f"    o_{rn}_req       <= ext_rreq_{rn}" + (f" or ext_wreq_{rn};" if wr_m else ";"))
            a(f"    o_{rn}_req_is_wr <= " + (f"ext_wreq_{rn};" if wr_m else "'0';"))
            if r.mementries:
                k = r.mem_aw - 2
                rd_a = f'(arskd_addr({k - 1} downto 0) & "00")'
                if wr_m:
                    wr_a = f'(awskd_addr({k - 1} downto 0) & "00")'
                    a(f"    o_{rn}_addr      <= {wr_a} when ext_wreq_{rn} = '1' else {rd_a};")
                else:
                    a(f"    o_{rn}_addr      <= {rd_a};")
            if wr_m:
                a(f"    o_{rn}_wr_data   <= wskd_data;")
                a(f"    o_{rn}_wr_biten  <= expand_be(wskd_strb) and {_vhdl_hex32(wr_m)};")
        a("")

    # IP-side outputs
    outs = []
    for r in regs:
        if r.alias:
            continue
        for f in sorted(r.fields, key=lambda f: f.lsb):
            b = fbase(r, f)
            if f.counter:
                outs.append(
                    f"    o_{b} <= c_{b}(0);" if f.width == 1 else f"    o_{b} <= std_logic_vector(c_{b});"
                )
            elif f.kind in STORED_KINDS:
                outs.append(f"    o_{b} <= {_vhdl_slice(f's_{n(r)}', f)};")
            elif f.kind == "RW":
                outs.append(f"    o_{b} <= {_vhdl_slice(f'r_{n(r)}', f)};")
            elif f.kind == "PULSE":
                outs.append(f"    o_{b} <= {_vhdl_slice(f'p_{n(r)}', f)};")
            if f.kind in FLAG_KINDS and f.hw == "rw":
                outs.append(f"    o_{b} <= {read_val[(r.name, f.name)]};")
    if outs:
        a("    -- IP-side outputs")
        B.extend(outs)
        a("")

    # Interrupt output
    if irq_flags:
        irq_terms = []
        for r, f, v in irq_flags:
            hit = spec.ref_field(r, f.irq_enable or f.irq_mask) if (f.irq_enable or f.irq_mask) else None
            if hit is None:
                irq_terms.append(v if f.width == 1 else f"or_reduce({v})")
            else:
                g = read_val[(hit[0].name, hit[1].name)]
                gated_v = f"({v} and {g})" if f.irq_enable else f"({v} and (not {g}))"
                irq_terms.append(gated_v if f.width == 1 else f"or_reduce({gated_v})")
        a("    -- Interrupt: any enabled / unmasked IRQ flag bit is set")
        a("    o_irq <= " + " or ".join(irq_terms) + ";")
        a("")

    # Read data mux (combinational) + two generate branches for axil_read_data (RST-11/RST-13)
    if not uses_rd_mux_proc:
        a("    -- Read data mux (external registers return data on rd_ack)")
        a("    rd_mux_data <= (others => '0');")
        a("")
    else:
        rd_sens = ["ar_idx"]
        for r in regs:
            target_r = spec.primary(r) if r.alias else r
            for f in target_r.fields:
                if f.counter:
                    rd_sens.append(f"c_{fbase(target_r, f)}")
                elif f.kind == "RW":
                    rd_sens.append(f"r_{n(target_r)}")
                elif f.kind in STORED_KINDS:
                    rd_sens.append(f"s_{n(target_r)}")
                elif f.kind in STICKY_KINDS:
                    rd_sens.append(f"k_{n(target_r)}")
                elif f.kind == "W1C":
                    rd_sens.append(f"f_{n(target_r)}")
                elif f.kind == "RO":
                    b = fbase(target_r, f)
                    rd_sens.append(f"s2_{b}" if f.sync else f"i_{b}")
        for r in wide:
            rn = n(r)
            if r.buffer_reads and r.rbuffer_trigger:
                rd_sens.append(f"rb_{rn}")
            elif r.buffer_reads:
                rd_sens.append(f"v_{rn}")
                rd_sens.append(f"rb_{rn}")
            else:
                rd_sens.append(f"v_{rn}")

        a("    -- Read data mux")
        a(f"    rd_mux_proc : process ({', '.join(_dedup(rd_sens))})")
        a("    begin")
        a("        case ar_idx is")
        for r in all_regs:
            if r.external:
                continue
            if not r.wordwise:
                a(f"            when {idx_lit(r)} =>")
                a(f"                rd_mux_data <= {_vhdl_concat(r, read_val)};")
            else:
                rn = n(r)
                for k in range(r.words):
                    if r.buffer_reads and r.rbuffer_trigger:
                        v = f"rb_{rn}({32 * k + 31} downto {32 * k})"
                    elif r.buffer_reads and k:
                        v = f"rb_{rn}({32 * k - 1} downto {32 * k - 32})"
                    else:
                        v = f"v_{rn}({32 * k + 31} downto {32 * k})"
                    a(f"            when {idx_lit(r, k)} =>")
                    a(f"                rd_mux_data <= {v};")
        a("            when others =>")
        a("                rd_mux_data <= (others => '0');")
        a("        end case;")
        a("    end process rd_mux_proc;")
        a("")

    a("    -- AXI read data register: reset only when OPT_LOWPOWER is true (RST-11, RST-12, RST-13)")
    a("    READ_DATA_LOWPOWER : if OPT_LOWPOWER generate")
    a("        read_data_proc : process (S_AXI_ACLK, S_AXI_ARESETN)")
    a("        begin")
    a("            if S_AXI_ARESETN = '0' then")
    a("                axil_read_data <= (others => '0');")
    a("            elsif rising_edge(S_AXI_ACLK) then")
    a("                if axil_read_valid = '0' or S_AXI_RREADY = '1' then")
    a("                    if axil_read_ready = '1' then")
    a("                        axil_read_data <= rd_mux_data;")
    a("                    else")
    a("                        axil_read_data <= (others => '0');")
    a("                    end if;")
    for r in exts:
        rn = n(r)
        a(f"                    if ext_rack_{rn} = '1' then")
        a(
            f"                        axil_read_data <= i_{rn}_rd_data and "
            f"{_vhdl_hex32(r.mask_of('RW', 'RO'))};"
        )
        a("                    end if;")
    a("                end if;")
    a("            end if;")
    a("        end process read_data_proc;")
    a("    end generate READ_DATA_LOWPOWER;")
    a("")
    a("    READ_DATA_PLAIN : if not OPT_LOWPOWER generate")
    a("        read_data_proc : process (S_AXI_ACLK)")
    a("        begin")
    a("            if rising_edge(S_AXI_ACLK) then")
    a("                if axil_read_valid = '0' or S_AXI_RREADY = '1' then")
    a("                    axil_read_data <= rd_mux_data;")
    for r in exts:
        rn = n(r)
        a(f"                    if ext_rack_{rn} = '1' then")
        a(
            f"                        axil_read_data <= i_{rn}_rd_data and "
            f"{_vhdl_hex32(r.mask_of('RW', 'RO'))};"
        )
        a("                    end if;")
    a("                end if;")
    a("            end if;")
    a("        end process read_data_proc;")
    a("    end generate READ_DATA_PLAIN;")

    # Error responses (SLVERR)
    if spec.has_err:
        a("")
        a("    -- Error responses (SLVERR)")
        bad = "10" if spec.err_if_bad_addr else "00"
        mems = [r for r in all_regs if r.mementries]
        for d, idx_sig, ready, ok in (
            ("b", "aw_idx", "axil_write_ready", "sw_writable"),
            ("r", "ar_idx", "axil_read_ready", "sw_readable"),
        ):
            a(f"    {d}resp_proc : process (S_AXI_ACLK, S_AXI_ARESETN)")
            a("    begin")
            a("        if S_AXI_ARESETN = '0' then")
            a(f'            axil_{d}resp <= "00";')
            a("        elsif rising_edge(S_AXI_ACLK) then")
            a(f"            if {ready} = '1' then")
            ind = "                "
            if mems:
                full_m = next((r for r in mems if _hit_vhdl(r, idx_sig, aw) is None), None)
                if full_m is not None:
                    v = "10" if spec.err_if_bad_rw and not getattr(full_m, ok) else "00"
                    a(f'{ind}axil_{d}resp <= "{v}";')
                    a("            end if;")
                    a("        end if;")
                    a(f"    end process {d}resp_proc;")
                    continue
                for i, r in enumerate(mems):
                    v = "10" if spec.err_if_bad_rw and not getattr(r, ok) else "00"
                    kw = "if" if i == 0 else "elsif"
                    a(f"{ind}{kw} {_hit_vhdl(r, idx_sig, aw)} then")
                    a(f'{ind}    axil_{d}resp <= "{v}";')
                a(f"{ind}else")
                ind = "                    "
            a(f"{ind}case {idx_sig} is")
            for r in all_regs:
                if r.mementries:
                    continue
                v = "10" if spec.err_if_bad_rw and not getattr(r, ok) else "00"
                for k in range(r.words):
                    a(f"{ind}    when {idx_lit(r, k)} =>")
                    a(f'{ind}        axil_{d}resp <= "{v}";')
            a(f"{ind}    when others =>")
            a(f'{ind}        axil_{d}resp <= "{bad}";')
            a(f"{ind}end case;")
            if mems:
                a("                end if;")
            a("            end if;")
            a("        end if;")
            a(f"    end process {d}resp_proc;")

    a("")
    a("end architecture rtl;")
    a("")

    return "\n".join(H + E + D + B)


def gen_pk_vhdl(spec: ModuleSpec) -> str:
    """Generate a VHDL-93 packed AXI4-Lite wrapper (<module>_pk.vhd) around gen_vhdl(spec)."""
    from . import vhdlparse as VP

    rtl = gen_vhdl(spec)
    entity = VP.parse_entity(rtl, spec.module)
    return VP.gen_vhdl_pack_wrapper(entity, f"{spec.module}_pk")

