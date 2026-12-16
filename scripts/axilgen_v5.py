"""
axilgen_v5.py - V5 (AXI protocol + register function) proof of the slaves axilgen generates

docs/ROADMAP_VHDL.md, V5 and steps 3.3 / 3.3b; docs/AXI_VERIFICATION_STANDARD.md AXV-01..12, 24, 25, 26.

For a register map (axilgen.ModuleSpec) and a parameter set (OPT_SKIDBUFFER, OPT_LOWPOWER,
C_AXI_ADDR_WIDTH) this script
  1. generates the slave with axilgen.gen_verilog (the code that is shipped, unchanged),
  2. replaces its (unused) ZipCPU `ifdef FORMAL` section in a temporary copy by a harness:
       - verif/axil/faxil_slave_props.v on the AXI port: protocol rules AXV-01..11, the
         accepted-but-unanswered transfers kept oldest first;
       - the link to the bus: every write the slave carries out ("write commit",
         axil_write_ready) uses the address / data / strobes of the oldest AW and W on the bus that
         it has not answered yet, every read ("read commit", axil_read_ready) the oldest AR;
       - a reference model of the register map, written here from the spec and not from
         gen_verilog's code: per field kind (RW, RO, RO sync, PULSE, W1C, W1C irq, CONST) and per
         access strobe (wr_strobe, rd_strobe) the value of every IP-side output in every clock and
         the read data of every read (AXV-24); unused offsets read 0, writes to them change
         nothing, only address bits [REG_AW+1:2] are decoded;
       - with OPT_LOWPOWER: RDATA is 0 while RVALID is low;
  3. runs SymbiYosys (k-induction, `mode prove`) on it.
The harness reads internal signals of the easyaxil template (axil_write_ready, axil_read_ready),
which is why it sits inside a temporary copy of the module; the logic of the copy is the shipped one.

Mutation tests (AXV-26, tests/test_axilgen_v5.py) change the generated text in small ways and
check that the proof fails.

Usage (WSL, oss-cad-suite on PATH):
  python3 scripts/axilgen_v5.py               all register maps of SPECS x parameter matrix
  python3 scripts/axilgen_v5.py allkinds      one register map
"""

import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from axil_studio.core import axilgen as G               # noqa: E402
from axil_studio.core.axilgen import FieldSpec as F, ModuleSpec, RegSpec as R   # noqa: E402

PROPS = os.path.join(ROOT, "verif", "axil", "faxil_slave_props.v")
WB2AXIP_SLAVE = os.path.join(ROOT, "verif", "axil", "wb2axip", "faxil_slave.v")
SKID = os.path.join(ROOT, "hdl", "v2005", "common", "skidbuffer.v")
DEPTH = 12          # k-induction depth
F_MAXWAIT = 4       # AXV-06: clocks the slave may keep the manager waiting

# ---------------------------------------------------------------------------- register maps
SPECS = {
    # every field kind and both strobes, several kinds mixed in one register, an unused offset
    "allkinds": ModuleSpec("v5_allkinds", "", [
        R("CTRL", 0x00, fields=[F("EN", 0, 1, "RW", 1), F("MODE", 4, 3, "RW", 5),
                                F("DIV", 16, 16, "RW", 0x1234)]),
        R("STAT", 0x04, rd_strobe=True, fields=[F("BUSY", 0, 1, "RO"), F("LVL", 8, 8, "RO", sync=True),
                                                F("ID", 24, 8, "CONST", 0xA5)]),
        R("CMD", 0x08, wr_strobe=True, fields=[F("GO", 0, 1, "PULSE"), F("ARG", 8, 4, "PULSE")]),
        R("EVT", 0x0C, fields=[F("DONE", 0, 1, "W1C", irq=True), F("ERR", 3, 2, "W1C", irq=True),
                               F("INFO", 9, 1, "W1C")]),
        R("MIX", 0x14, wr_strobe=True, rd_strobe=True,
          fields=[F("A", 0, 4, "RW", 0xC), F("B", 4, 2, "RO"), F("C", 6, 1, "PULSE"),
                  F("D", 7, 1, "W1C", irq=True), F("E", 8, 8, "CONST", 0x3C), F("F", 31, 1, "RW")]),
    ]),
    # one register (REG_AW = 1: index 1 is unused)
    "single": ModuleSpec("v5_single", "", [R("VAL", 0x00, fields=[F("VAL", 0, 32, "RW", 0xDEADBEEF)])]),
    # read-only map: no write logic besides the handshake
    "readonly": ModuleSpec("v5_readonly", "", [
        R("ID", 0x00, fields=[F("ID", 0, 32, "CONST", 0x0123ABCD)]),
        R("PINS", 0x04, fields=[F("PINS", 0, 32, "RO")]),
        R("SYN", 0x08, rd_strobe=True, fields=[F("SYN", 0, 16, "RO", sync=True)])]),
    # the SystemRDL kinds (3.3b): woset / wot / rset fields, wzc / rclr event flags, alias registers
    # (GPIO-style SET / CLEAR / TOGGLE / read-only view of an output register, and an alias writing
    # the woset / wot / rset fields), a pulse field sharing bits with a read-only field
    "rdl": ModuleSpec("v5_rdl", "", [
        R("CTRL", 0x00, fields=[F("EN", 0, 1, "RW", 1), F("SETB", 1, 4, "W1S", 3), F("TOG", 8, 4, "W1T", 5),
                                F("SEM", 16, 1, "RS"), F("DATA", 24, 8, "RW", 0x80)]),
        R("EVT", 0x08, fields=[F("A", 0, 4, "W0C", irq=True), F("B", 8, 1, "RC", irq=True),
                               F("C", 12, 2, "RC"), F("D", 16, 1, "W1C", irq=True), F("E", 20, 3, "W0C")]),
        R("FIFO", 0x0C, wr_strobe=True, rd_strobe=True,
          fields=[F("PUSH", 0, 8, "PULSE"), F("LEVEL", 0, 8, "RO"), F("FLAGS", 8, 2, "RO"), F("CLR", 9, 1, "PULSE")]),
        R("OUTP", 0x10, fields=[F("VAL", 0, 16, "RW", 0x00F0)]),
        R("SETR", 0x14, wr_strobe=True, alias="OUTP", fields=[F("VAL", 0, 16, "W1S")]),
        R("CLRR", 0x18, alias="OUTP", fields=[F("VAL", 0, 16, "W1C")]),
        R("TGLR", 0x1C, alias="OUTP", fields=[F("VAL", 0, 16, "W1T")]),
        R("VIEW", 0x20, rd_strobe=True, alias="OUTP", fields=[F("VAL", 0, 16, "RO")]),
        R("CTRLA", 0x24, alias="CTRL", fields=[F("TOG", 8, 4, "RW"), F("SETB", 1, 4, "W1C"), F("SEM", 16, 1, "W1S"),
                                               F("DATA", 24, 8, "W1T")]),
    ]),
    # SystemRDL swwe / swwel (3.3b batch E): input enables and field enables (RW, RO, W1S), on RW (with and
    # without hwset, through an alias), W1S / W1T / RS, W1C and W0C fields, with swmod
    "swe": ModuleSpec("v5_swe", "", [
        R("CTRL", 0x00, fields=[F("LOCK", 0, 1, "RW"), F("UNLK", 1, 1, "W1S"), F("MODE", 4, 4, "RW", 3, swwel="LOCK",
                                                                               swmod=True),
                                F("SPEED", 8, 8, "RW", 0x40, swwe="true"), F("KEY", 16, 1, "RO"),
                                F("LIM", 20, 4, "RW", 9, swwe="KEY", hwset=True)]),
        R("STO", 0x04, fields=[F("S", 0, 4, "W1S", swwe="CTRL.UNLK"), F("T", 4, 4, "W1T", swwel="true"),
                               F("Q", 8, 8, "RS", 0x11, swwe="true")]),
        R("FLAGS", 0x08, fields=[F("F1", 0, 4, "W1C", swwe="true", swmod=True), F("F0", 8, 2, "W0C", swwel="CTRL.LOCK"),
                                 F("F2", 12, 2, "W1C")]),
        R("CTRL_AL", 0x0C, alias="CTRL", fields=[F("MODE", 4, 4, "RW"), F("SPEED", 8, 8, "RW")]),
    ]),
    # SystemRDL wide registers (3.3b batch D): 64 bits unbuffered with a field across the words,
    # 64 bits with a write buffer, 128 bits with read and write buffers and an input across words,
    # a 64-bit read-buffered register of inputs (a timestamp), next to 32-bit registers
    "wide": ModuleSpec("v5_wide", "", [
        R("CTRL", 0x00, fields=[F("EN", 0, 1, "RW", 1), F("ST", 8, 8, "RO")]),
        R("PLAIN", 0x08, regwidth=64, fields=[F("LOW", 0, 12, "RW", 0x123), F("MID", 24, 16, "RW", 0xBEEF),
                                              F("ID", 40, 8, "CONST", 0x5A), F("HI", 56, 8, "RW")]),
        R("WBUF", 0x10, regwidth=64, buffer_writes=True,
          fields=[F("A", 0, 20, "RW", 0x12345), F("B", 28, 36, "RW", 0x9_8765_4321)]),
        R("BIG", 0x20, regwidth=128, buffer_writes=True, buffer_reads=True,
          fields=[F("X", 0, 40, "RW", 1), F("SAMPLE", 40, 48, "RO"), F("Y", 96, 32, "RW", 0xCAFE0000)]),
        R("STAMP", 0x30, regwidth=64, buffer_reads=True, fields=[F("T", 0, 64, "RO")]),
        R("LAST", 0x38, fields=[F("V", 0, 32, "RW", 7)]),
    ]),
    # SystemRDL counters (3.3b batch C): up, up / down, down only, steps > 1, saturation, thresholds,
    # overflow / underflow, RW (the bus writes it) and RC (a read clears it), 32 bits wide, a counter
    # next to an RW field the IP writes and an RW field, swmod / swacc of a counter
    "cnt": ModuleSpec("v5_cnt", "", [
        R("CNT0", 0x00, fields=[F("EVTS", 0, 16, "RW", counter=True, incrthreshold=100, overflow=True, swmod=True),
                                F("LVL", 16, 8, "RW", 0x10, counter=True, incrvalue=3, decrvalue=2, incrsaturate=True,
                                  decrsaturate=True, incrthreshold=200, decrthreshold=5)]),
        R("CNT1", 0x04, fields=[F("HITS", 0, 8, "RC", counter=True, overflow=True, swacc=True),
                                F("DOWN", 8, 4, "RC", counter=True, decrvalue=1, underflow=True, decrthreshold=0,
                                  swmod=True),
                                F("WRAP", 24, 8, "RW", 0x80, counter=True, incrvalue=5, decrvalue=7, overflow=True,
                                  underflow=True)]),
        R("MIX", 0x08, fields=[F("CTRL", 0, 4, "RW", 2, hwset=True), F("C", 8, 8, "RW", counter=True),
                               F("PLAIN", 16, 4, "RW", 9)]),
        R("W32", 0x0C, fields=[F("W32", 0, 32, "RW", counter=True, incrvalue=0x10000, decrvalue=1, overflow=True)]),
    ]),
    # SystemRDL properties of 3.3b batch B: fields the IP also writes (we / hwset / hwclr, sw has
    # precedence), swmod / swacc strobes, flag value outputs (hw = rw), edge interrupts and enable /
    # mask, an alias writing fields the IP also writes
    "hwb": ModuleSpec("v5_hwb", "", [
        R("CTRL", 0x00, fields=[F("EN", 0, 1, "RW", 1, hwclr=True, swmod=True),
                                F("MODE", 4, 4, "RW", 3, we=True, hwset=True, hwclr=True, swacc=True),
                                F("SETB", 8, 4, "W1S", hwset=True), F("TOG", 12, 4, "W1T", 5, hwclr=True, swmod=True),
                                F("SEM", 16, 1, "RS", we=True, swmod=True), F("DATA", 24, 8, "RW", swacc=True)]),
        R("EVT", 0x04, fields=[F("A", 0, 4, "W1C", irq=True, intr_type="posedge", irq_enable="IEN.A", hw="rw", swmod=True),
                               F("B", 8, 1, "W0C", irq=True, intr_type="negedge", irq_mask="IEN.MB"),
                               F("C", 12, 2, "RC", irq=True, intr_type="bothedge", hw="rw", swmod=True, swacc=True),
                               F("D", 16, 1, "W1C", irq=True, irq_enable="IEN.D", swacc=True)]),
        R("IEN", 0x08, fields=[F("A", 0, 4, "RW"), F("MB", 8, 1, "RW"), F("D", 16, 1, "W1S")]),
        R("STAT", 0x0C, fields=[F("LVL", 0, 8, "RO", swacc=True)]),
        R("CTRLA", 0x10, alias="CTRL", fields=[F("MODE", 4, 4, "W1S"), F("EN", 0, 1, "W1C"), F("TOG", 12, 4, "W1T"),
                                               F("SEM", 16, 1, "RW")]),
    ]),
    # PeakRDL buffer triggers (3.3b batch D): a write buffer committed by an RW field, read buffers
    # latched by a PULSE field and by a synchronized input field, input triggers on both buffers of a
    # wide register, both buffers triggered by another register (a write of it commits, a read of it
    # latches) and a wide register committed by its top word but latched by a field
    "trig": ModuleSpec("v5_trig", "", [
        R("CTRL", 0x00, fields=[F("GO", 0, 1, "RW"), F("LATCH", 4, 1, "PULSE"), F("SNAP", 8, 1, "RO", sync=True),
                                F("MODE", 12, 4, "RW", 6)]),
        R("CFG", 0x04, buffer_writes=True, wbuffer_trigger="CTRL.GO",
          fields=[F("A", 0, 16, "RW", 0x1234), F("B", 20, 12, "RW", 0xABC)]),
        R("CNT", 0x08, buffer_reads=True, rbuffer_trigger="CTRL.LATCH", fields=[F("N", 0, 32, "RO")]),
        R("TS", 0x10, regwidth=64, buffer_reads=True, rbuffer_trigger="CTRL.SNAP", fields=[F("T", 0, 64, "RO")]),
        R("PAIR", 0x18, regwidth=64, buffer_writes=True, wbuffer_trigger="true", buffer_reads=True,
          rbuffer_trigger="true", fields=[F("X", 0, 40, "RW", 0x55), F("Y", 48, 16, "RO")]),
        R("KICK", 0x20, fields=[F("K", 0, 8, "RW", 1)]),
        R("DATA", 0x24, buffer_writes=True, wbuffer_trigger="KICK", buffer_reads=True, rbuffer_trigger="KICK",
          fields=[F("D", 0, 32, "RW", 0xFEED)]),
        R("MIXD", 0x28, regwidth=64, buffer_writes=True, buffer_reads=True, rbuffer_trigger="CTRL.LATCH",
          fields=[F("Z", 0, 64, "RW", 3)]),
    ]),
    # SystemRDL external registers and PeakRDL err_if_bad_addr / err_if_bad_rw (3.3b batch F): an
    # external register with RW and RO fields, a read-only one (no write side), next to an RW, a
    # read-only and a write-only register and unused offsets
    "ext": ModuleSpec("v5_ext", "", [
        R("CTRL", 0x00, fields=[F("EN", 0, 1, "RW", 1), F("MODE", 4, 4, "RW", 5)]),
        R("XRW", 0x04, external=True, fields=[F("A", 0, 16, "RW"), F("B", 20, 8, "RO")]),
        R("XRO", 0x08, external=True, fields=[F("ID", 0, 32, "RO")]),
        R("STAT", 0x0C, fields=[F("LVL", 0, 8, "RO"), F("CLR", 8, 1, "RC")]),
        R("KICK", 0x10, wr_strobe=True, fields=[F("GO", 0, 1, "PULSE")]),
        R("LAST", 0x18, fields=[F("V", 0, 32, "RW", 7)]),
    ], err_if_bad_addr=True, err_if_bad_rw=True),
    # external registers without error responses; error responses without external registers
    "ext2": ModuleSpec("v5_ext2", "", [
        R("XA", 0x00, external=True, fields=[F("D", 0, 32, "RW")]),
        R("XB", 0x04, external=True, fields=[F("D", 0, 8, "RW"), F("S", 8, 8, "RO")]),
        R("CTRL", 0x08, fields=[F("EN", 0, 1, "RW")]),
    ]),
    # SystemRDL mem windows (3.3b batch F): an RW window of 4 entries and a read-only one of 2 between
    # an external register and internal ones, with the error responses; a window filling the whole map
    "mem": ModuleSpec("v5_mem", "", [
        R("CTRL", 0x00, fields=[F("EN", 0, 1, "RW", 1)]),
        R("XR", 0x04, external=True, fields=[F("D", 0, 16, "RW")]),
        R("ROM", 0x08, external=True, mementries=2, fields=[F("W", 0, 32, "RO")]),
        R("RAM", 0x10, external=True, mementries=4, fields=[F("LO", 0, 16, "RW"), F("HI", 24, 8, "RW")]),
        R("STAT", 0x20, fields=[F("ST", 0, 4, "RO")]),
    ], err_if_bad_addr=True, err_if_bad_rw=True),
    "memonly": ModuleSpec("v5_memonly", "", [
        R("MBUF", 0x00, external=True, mementries=4, fields=[F("D", 0, 32, "RW")]),
    ]),
    "err": ModuleSpec("v5_err", "", [
        R("CTRL", 0x00, fields=[F("EN", 0, 1, "RW")]),
        R("STAT", 0x04, fields=[F("ST", 0, 4, "RO")]),
        R("CMD", 0x0C, fields=[F("GO", 0, 1, "PULSE"), F("ARG", 4, 4, "PULSE")]),
    ], err_if_bad_addr=True),
    # a sparse map with a high offset (REG_AW = 4) and full-width W1C / PULSE registers
    "sparse": ModuleSpec("v5_sparse", "", [
        R("FLAGS", 0x00, fields=[F("FLAGS", 0, 32, "W1C", irq=True)]),
        R("KICK", 0x24, wr_strobe=True, fields=[F("KICK", 0, 32, "PULSE")]),
        R("LAST", 0x3C, fields=[F("LAST", 0, 32, "RW", 0x80000001)])]),
}

# OPT_SKIDBUFFER, OPT_LOWPOWER, extra address bits above the decoded ones (aliases)
MATRIX = [(0, 0, 0), (0, 1, 2), (1, 0, 1), (1, 1, 0)]


def _ext(width, e):
    """e zero-extended to 32 bits."""
    return e if width == 32 else f"{{{32 - width}'h0, {e}}}"


def _bits(f):
    return f"[{f.msb}:{f.lsb}]"


def _strobed(data, strb):
    """32-bit expression: the WSTRB-selected bytes of data, 0 elsewhere."""
    return "{ " + ", ".join(f"({strb}[{k}] ? {data}[{8*k+7}:{8*k}] : 8'h0)" for k in (3, 2, 1, 0)) + " }"


def _merge(old, data, strb):
    return "{ " + ", ".join(f"({strb}[{k}] ? {data}[{8*k+7}:{8*k}] : {old}[{8*k+7}:{8*k}])"
                            for k in (3, 2, 1, 0)) + " }"


def trigger_model(spec, r, which, aw):
    """Model expression of the buffer trigger of r ("w" / "r"), from the SystemRDL meaning: an input,
    a write of another register's top word / a read of its lowest word, or a 1-bit field's value."""
    t = getattr(r, which + "buffer_trigger")
    if t == "true":
        return f"i_{r.name.lower()}_{which}buffer_trigger"
    tg = spec.trigger_reg(r, t)
    if tg is not None:
        return f"(f_wc && f_widx == {aw}'d{tg.index + tg.words - 1})" if which == "w" else \
            f"(f_rc && f_ridx == {aw}'d{tg.index})"
    fr, ff = spec.ref_field(r, t)
    b = G.fbase(fr, ff)
    return {"RW": f"m_rw_{fr.name.lower()}[{ff.lsb}]", "PULSE": f"m_pu_{fr.name.lower()}[{ff.lsb}]",
            "RO": f"m_s2_{b}" if ff.sync else f"i_{b}"}[ff.kind]


def wide_model(a, r, aw, outs, invariants, model_rd, spec=None):
    """Model of a SystemRDL wide register, kept apart from the generator's form: the value byte by
    byte; buffer_writes: the bytes written to the words below the top one wait with a valid bit each
    and replace the register's bytes when the top word is written; buffer_reads: a read of word 0
    returns the value and latches the words above it, which then read the latched bytes. With a
    buffer trigger: every byte written waits for the write trigger, the read trigger latches every
    word."""
    n, N, W = r.name.lower(), r.regwidth, r.words
    m = r.mask_of("RW")
    hit = lambda k: f"(f_wc && f_widx == {aw}'d{r.index + k})"
    byte = lambda x, i: f"{x}[{8 * i + 7}:{8 * i}]"
    wt = trigger_model(spec, r, "w", aw) if r.buffer_writes and r.wbuffer_trigger else None
    rt = trigger_model(spec, r, "r", aw) if r.buffer_reads and r.rbuffer_trigger else None
    if m:
        a(f"\treg\t[{N - 1}:0]\tm_wd_{n};")
    if m and wt:
        nb = 4 * W
        a(f"\treg\t[{N - 1}:0]\tm_wp_{n};\t// bytes waiting for the trigger")
        a(f"\treg\t[{nb - 1}:0]\tm_wv_{n};\t// which of them were written")
        a("\talways @(posedge S_AXI_ACLK)")
        a(f"\tif (!S_AXI_ARESETN) begin m_wp_{n} <= 0; m_wv_{n} <= 0; end")
        a("\telse begin")
        a(f"\t\tif ({wt}) m_wv_{n} <= 0;")
        for k in range(W):
            for j in range(4):
                i = 4 * k + j
                a(f"\t\tif ({hit(k)} && f_wstrb[{j}]) begin {byte('m_wp_' + n, i)} <= {byte('f_wdata', j)};"
                  f" m_wv_{n}[{i}] <= 1'b1; end")
        a("\tend")
        new = [f"(m_wv_{n}[{i}] ? {byte('m_wp_' + n, i)} : {byte('m_wd_' + n, i)})" for i in range(nb - 1, -1, -1)]
        a("\talways @(posedge S_AXI_ACLK)")
        a(f"\tif (!S_AXI_ARESETN) m_wd_{n} <= {N}'h{r.reset_value & m:X};")
        a(f"\telse if ({wt}) m_wd_{n} <= {{ " + ", ".join(new) + f" }} & {N}'h{m:X};")
        invariants += [f"m_wp_{n} == wb_{n}", f"m_wv_{n} == wbe_{n}"]
    elif m and r.buffer_writes:
        nb = 4 * (W - 1)
        a(f"\treg\t[{N - 33}:0]\tm_wp_{n};\t// bytes waiting for the commit")
        a(f"\treg\t[{nb - 1}:0]\tm_wv_{n};\t// which of them were written")
        a("\talways @(posedge S_AXI_ACLK)")
        a(f"\tif (!S_AXI_ARESETN) begin m_wp_{n} <= 0; m_wv_{n} <= 0; end")
        a("\telse begin")
        for k in range(W - 1):
            for j in range(4):
                i = 4 * k + j
                a(f"\t\tif ({hit(k)} && f_wstrb[{j}]) begin {byte('m_wp_' + n, i)} <= {byte('f_wdata', j)};"
                  f" m_wv_{n}[{i}] <= 1'b1; end")
        a(f"\t\tif ({hit(W - 1)}) m_wv_{n} <= 0;")
        a("\tend")
        top = [f"(f_wstrb[{j}] ? {byte('f_wdata', j)} : {byte('m_wd_' + n, nb + j)})" for j in (3, 2, 1, 0)]
        low = [f"(m_wv_{n}[{i}] ? {byte('m_wp_' + n, i)} : {byte('m_wd_' + n, i)})" for i in range(nb - 1, -1, -1)]
        a("\talways @(posedge S_AXI_ACLK)")
        a(f"\tif (!S_AXI_ARESETN) m_wd_{n} <= {N}'h{r.reset_value & m:X};")
        a(f"\telse if ({hit(W - 1)}) m_wd_{n} <= {{ " + ", ".join(top + low) + f" }} & {N}'h{m:X};")
        invariants += [f"m_wp_{n} == wb_{n}", f"m_wv_{n} == wbe_{n}"]
    elif m:
        a("\talways @(posedge S_AXI_ACLK)")
        a(f"\tif (!S_AXI_ARESETN) m_wd_{n} <= {N}'h{r.reset_value & m:X};")
        a("\telse begin")
        for k in range(W):
            for j in range(4):
                i = 4 * k + j
                mb = (m >> (8 * i)) & 0xFF
                if mb:
                    a(f"\t\tif ({hit(k)} && f_wstrb[{j}]) {byte('m_wd_' + n, i)} <= {byte('f_wdata', j)} & 8'h{mb:02X};")
        a("\tend")
    if m:
        invariants += [f"m_wd_{n} == r_{n}", f"(m_wd_{n} & ~{N}'h{m:X}) == 0"]
    parts = []
    for f in r.fields:
        b = G.fbase(r, f)
        e = {"RW": f"m_wd_{n}[{f.msb}:{f.lsb}]", "RO": f"i_{b}",
             "CONST": f"{f.width}'h{f.reset & ((1 << f.width) - 1):X}"}[f.kind]
        if f.kind == "RW":
            outs.append((f"o_{b}", e))
        parts.append(f"({{ {N - f.width}'h0, {e} }} << {f.lsb})" if f.width < N else e)
    a(f"\twire\t[{N - 1}:0]\tm_live_{n} = " + " | ".join(parts) + ";")
    if rt:
        a(f"\treg\t[{N - 1}:0]\tm_rb_{n};")
        a("\talways @(posedge S_AXI_ACLK)")
        a(f"\tif (!S_AXI_ARESETN) m_rb_{n} <= 0;")
        a(f"\telse if ({rt}) m_rb_{n} <= m_live_{n};")
        invariants.append(f"m_rb_{n} == rb_{n}")
        for k in range(W):
            model_rd[(r.name, k)] = f"m_rb_{n}[{32 * k + 31}:{32 * k}]"
        return
    if r.buffer_reads:
        a(f"\treg\t[{N - 1}:32]\tm_rb_{n};")
        a("\talways @(posedge S_AXI_ACLK)")
        a(f"\tif (!S_AXI_ARESETN) m_rb_{n} <= 0;")
        a(f"\telse if (f_rc && f_ridx == {aw}'d{r.index}) m_rb_{n} <= m_live_{n}[{N - 1}:32];")
        invariants.append(f"m_rb_{n} == rb_{n}")
    for k in range(W):
        src = f"m_rb_{n}" if r.buffer_reads and k else f"m_live_{n}"
        model_rd[(r.name, k)] = f"{src}[{32 * k + 31}:{32 * k}]"


def ext_model(a, r, aw, outs, invariants, model_rd):
    """Model of a SystemRDL external register (PeakRDL-regblock external interface): a write commit
    requests a write (data, bit enables of the RW fields) when it has RW fields, a read commit a read;
    the access waits until the IP's ack (in its clock or later); the read data is the IP's, taken with
    the ack."""
    n, wr = r.name.lower(), r.mask_of("RW")

    def hit(i):
        """f_widx / f_ridx is r (a memory window, SystemRDL mem: one of its entries)."""
        if not r.mementries:
            return f"{i} == {aw}'d{r.index}"
        k = r.mementries.bit_length() - 1
        return "1'b1" if k >= aw else f"{i}[{aw - 1}:{k}] == {aw - k}'d{r.index >> k}"
    a(f"\twire\tm_xrq_{n} = f_rc && {hit('f_ridx')};")
    a(f"\twire\tm_xwq_{n} = " + (f"f_wc && {hit('f_widx')};" if wr else "1'b0;"))
    for d, ack in (("r", f"i_{n}_rd_ack"), ("w", f"i_{n}_wr_ack")):
        if d == "w" and not wr:
            continue
        a(f"\treg\tm_x{d}p_{n};\t// {'read' if d == 'r' else 'write'} waiting for the ack")
        a("\talways @(posedge S_AXI_ACLK)")
        a(f"\tif (!S_AXI_ARESETN) m_x{d}p_{n} <= 0;")
        a(f"\telse if (m_x{d}q_{n}) m_x{d}p_{n} <= !{ack};")
        a(f"\telse if ({ack}) m_x{d}p_{n} <= 0;")
        invariants.append(f"m_x{d}p_{n} == ext_{d}p_{n}")
    outs.append((f"o_{n}_req", f"m_xrq_{n} || m_xwq_{n}"))
    outs.append((f"o_{n}_req_is_wr", f"m_xwq_{n}"))
    if r.mementries:                    # byte address of the entry, with the request
        k = r.mem_aw - 2
        outs.append((f"o_{n}_addr", (f"m_xwq_{n} ? {{ f_widx[{k - 1}:0], 2'b00 }} : " if wr else "")
                     + f"m_xrq_{n} ? {{ f_ridx[{k - 1}:0], 2'b00 }} : o_{n}_addr"))
    if wr:
        outs.append((f"o_{n}_wr_data", f"m_xwq_{n} ? f_wdata : o_{n}_wr_data"))
        bits = "{ " + ", ".join(f"{{8{{f_wstrb[{i}]}}}}" for i in (3, 2, 1, 0)) + " }"
        outs.append((f"o_{n}_wr_biten", f"m_xwq_{n} ? ({bits} & 32'h{wr:08X}) : o_{n}_wr_biten"))
    model_rd[r.name] = "32'h0"


def resp_model(a, spec, aw):
    """Expected BRESP / RRESP (PeakRDL err_if_bad_addr / err_if_bad_rw), taken at the commit."""
    used = {r.index + k: r for r in spec.regs for k in range(r.slots)}
    for d, c, i, ok, ans in (("b", "f_wc", "f_widx", "sw_writable", "S_AXI_BVALID"),
                             ("r", "f_rc", "f_ridx", "sw_readable", "S_AXI_RVALID")):
        bad = [k for k in range(1 << aw) if (k not in used and spec.err_if_bad_addr)
               or (k in used and spec.err_if_bad_rw and not getattr(used[k], ok))]
        a(f"\treg\t[1:0]\tm_{d}resp;\t// {'write' if d == 'b' else 'read'} response")
        a("\talways @(posedge S_AXI_ACLK)")
        a(f"\tif ({c}) m_{d}resp <= (" + (" || ".join(f"{i} == {aw}'d{k}" for k in bad) or "1'b0") + ") ? 2'b10 : 2'b00;")
        a(f"\talways @(*) if (f5_past_valid && S_AXI_ARESETN && {ans}) assert(S_AXI_{d.upper()}RESP == m_{d}resp);")


def harness(spec: ModuleSpec):
    """Verilog text of the V5 harness, placed inside the generated module."""
    aw = spec.reg_aw
    regs = spec.regs
    L = []
    a = L.append
    a("`ifdef\tAXIL_V5")
    a("\t// ---------------- V5 harness (scripts/axilgen_v5.py) ----------------")
    a("\twire\t[C_AXI_ADDR_WIDTH-1:0]\tf_aw_head, f_aw_next, f_ar_head, f_ar_next;")
    a("\twire\t[31:0]\tf_w_head_data, f_w_next_data;")
    a("\twire\t[3:0]\tf_w_head_strb, f_w_next_strb;")
    a("\twire\t[2:0]\tf_aw_cnt, f_w_cnt, f_ar_cnt;")
    a("\tfaxil_slave_props #(.AW(C_AXI_ADDR_WIDTH), .DW(32), .F_DEPTH(4), .F_LGDEPTH(3),")
    # external accesses: an ack up to one clock later
    a(f"\t\t.F_MAXWAIT({F_MAXWAIT + (G.EXT_WAIT if spec.externals else 0)}), .F_OPT_OKAY_ONLY(1'b{0 if spec.has_err else 1}))")
    a("\tfprops(.clk(S_AXI_ACLK), .resetn(S_AXI_ARESETN),")
    a("\t\t.AWVALID(S_AXI_AWVALID), .AWREADY(S_AXI_AWREADY), .AWADDR(S_AXI_AWADDR), .AWPROT(S_AXI_AWPROT),")
    a("\t\t.WVALID(S_AXI_WVALID), .WREADY(S_AXI_WREADY), .WDATA(S_AXI_WDATA), .WSTRB(S_AXI_WSTRB),")
    a("\t\t.BVALID(S_AXI_BVALID), .BREADY(S_AXI_BREADY), .BRESP(S_AXI_BRESP),")
    a("\t\t.ARVALID(S_AXI_ARVALID), .ARREADY(S_AXI_ARREADY), .ARADDR(S_AXI_ARADDR), .ARPROT(S_AXI_ARPROT),")
    a("\t\t.RVALID(S_AXI_RVALID), .RREADY(S_AXI_RREADY), .RDATA(S_AXI_RDATA), .RRESP(S_AXI_RRESP),")
    a("\t\t.f_aw_head(f_aw_head), .f_aw_next(f_aw_next), .f_w_head_data(f_w_head_data),")
    a("\t\t.f_w_head_strb(f_w_head_strb), .f_w_next_data(f_w_next_data), .f_w_next_strb(f_w_next_strb),")
    a("\t\t.f_ar_head(f_ar_head), .f_ar_next(f_ar_next),")
    a("\t\t.f_aw_cnt(f_aw_cnt), .f_w_cnt(f_w_cnt), .f_ar_cnt(f_ar_cnt));")
    a("")
    a("\treg\tf5_past_valid = 1'b0;")
    a("\talways @(posedge S_AXI_ACLK) f5_past_valid <= 1'b1;")
    a("")
    a("\t// The transfer a commit carries out: the oldest one not carried out yet, in the order")
    a("\t// \"accepted earlier (queue), then the one handshaking in this clock\". Carried out but not")
    a("\t// answered is at most one per direction: the response shown (B / R).")
    a("\twire\tf_wc = S_AXI_ARESETN && axil_write_ready;")
    a("\twire\tf_rc = S_AXI_ARESETN && axil_read_ready;")
    # an external access waiting for its ack is carried out and not answered too (like B / R shown)
    wans = "(S_AXI_BVALID || ext_wpend)" if spec.externals else "S_AXI_BVALID"
    rans = "(S_AXI_RVALID || ext_rpend)" if spec.externals else "S_AXI_RVALID"
    a(f"\twire\t[2:0]\tf_wdone = {wans} ? 1 : 0, f_rdone = {rans} ? 1 : 0;")
    a("\twire\tf_awq = f_aw_cnt > f_wdone, f_wq = f_w_cnt > f_wdone, f_arq = f_ar_cnt > f_rdone;")
    a("\twire\t[C_AXI_ADDR_WIDTH-1:0]\tf_waddr = !f_awq ? S_AXI_AWADDR")
    a(f"\t\t\t: {wans} ? f_aw_next : f_aw_head;")
    a(f"\twire\t[31:0]\tf_wdata = !f_wq ? S_AXI_WDATA : {wans} ? f_w_next_data : f_w_head_data;")
    a(f"\twire\t[3:0]\tf_wstrb = !f_wq ? S_AXI_WSTRB : {wans} ? f_w_next_strb : f_w_head_strb;")
    a("\twire\t[C_AXI_ADDR_WIDTH-1:0]\tf_raddr = !f_arq ? S_AXI_ARADDR")
    a(f"\t\t\t: {rans} ? f_ar_next : f_ar_head;")
    a(f"\twire\t[{aw-1}:0]\tf_widx = f_waddr[{aw+1}:2];")
    a(f"\twire\t[{aw-1}:0]\tf_ridx = f_raddr[{aw+1}:2];")
    a("")
    a("\t// a commit only for a transfer that was accepted (earlier or in this clock)")
    a("\talways @(*) if (S_AXI_ARESETN) begin")
    a("\t\tif (f_wc) assert((f_awq || (S_AXI_AWVALID && S_AXI_AWREADY))")
    a("\t\t\t\t&& (f_wq || (S_AXI_WVALID && S_AXI_WREADY)));")
    a("\t\tif (f_rc) assert(f_arq || (S_AXI_ARVALID && S_AXI_ARREADY));")
    a("\t\t// every accepted transfer is either answered (B/R shown) or waiting for its commit")
    a("\t\t// (the same counts as easyaxil's own faxil_slave invariants, on our queues)")
    a("\t\tassert(f_aw_cnt == f_wdone + ((OPT_SKIDBUFFER && !S_AXI_AWREADY) ? 1 : 0));")
    a("\t\tassert(f_w_cnt  == f_wdone + ((OPT_SKIDBUFFER && !S_AXI_WREADY)  ? 1 : 0));")
    a("\t\tassert(f_ar_cnt == f_rdone + ((OPT_SKIDBUFFER && !S_AXI_ARREADY) ? 1 : 0));")
    a("\t\t// a transfer accepted and not carried out waits in the skidbuffer: same contents")
    a("\t\tif (f_awq) assert(awskd_addr == f_waddr[C_AXI_ADDR_WIDTH-1:2]);")
    a("\t\tif (f_wq)  assert(wskd_data == f_wdata && wskd_strb == f_wstrb);")
    a("\t\tif (f_arq) assert(arskd_addr == f_raddr[C_AXI_ADDR_WIDTH-1:2]);")
    a("\t\t// the commit uses the bus transfer (address, data, strobes)")
    a("\t\tif (f_wc) assert(awskd_addr == f_waddr[C_AXI_ADDR_WIDTH-1:2]")
    a("\t\t\t\t&& wskd_data == f_wdata && wskd_strb == f_wstrb);")
    a("\t\tif (f_rc) assert(arskd_addr == f_raddr[C_AXI_ADDR_WIDTH-1:2]);")
    a("\tend")
    a("")
    # ------------------------------------------------------------ reference model
    a("\t// ---------------- reference model of the register map ----------------")
    model_rd = {}     # reg name -> 32-bit read expression
    outs = []         # (port, expression) compared every clock
    irq = []
    invariants = []   # model state == generated register (induction help)
    part = {}         # (register, field) -> read expression (an alias reads its primary's)
    a("\t// bytes written (from WSTRB)")
    a("\twire\t[31:0]\tf_wbytes = { {8{f_wstrb[3]}}, {8{f_wstrb[2]}}, {8{f_wstrb[1]}}, {8{f_wstrb[0]}} };")
    hits = lambda r: f"(f_wc && f_widx == {aw}'d{r.index})"

    def act(x, val=0, st=0, cl=0, tg=0):
        """x after a write: value on val bits (written bytes), set / clear / invert where a 1 is
        written on st / cl / tg bits."""
        e = x
        if val:
            e = f"(({e} & ~(f_wbytes & 32'h{val:08X})) | (f_wdata & f_wbytes & 32'h{val:08X}))"
        if st:
            e = f"({e} | (f_wdata & f_wbytes & 32'h{st:08X}))"
        if cl:
            e = f"({e} & ~(f_wdata & f_wbytes & 32'h{cl:08X}))"
        if tg:
            e = f"({e} ^ (f_wdata & f_wbytes & 32'h{tg:08X}))"
        return e

    def writers(r, x, own):
        """Verilog chain: the write to r itself (own), then the alias registers writing r."""
        e = f"{hits(r)} ? {own}"
        for al in regs:
            if al.alias and spec.primary(al) is r:
                m = sum(f.mask for f in r.fields if f.kind in ("RW",) + G.STORED_KINDS)
                w = act(x, al.alias_mask("RW") & m, al.alias_mask("W1S") & m,
                        al.alias_mask("W1C") & m, al.alias_mask("W1T") & m)
                e += f" : {hits(al)} ? {w}"
        return e + f" : {x}"

    def lanes(f):
        lo, hi = f.lsb // 8, f.msb // 8
        return f"f_wstrb[{lo}]" if lo == hi else f"(|f_wstrb[{hi}:{lo}])"

    def has_hw(r, kinds):
        return any(f.kind in kinds and (f.hwset or f.hwclr or f.we or f.swwe or f.swwel) for f in r.fields)

    def m_en(r, f):
        """1 while the bus may write field f (swwe / swwel), "" when it has no enable."""
        ref = f.swwe or f.swwel
        if not ref:
            return ""
        if ref == "true":
            e = f"i_{G.fbase(r, f)}_{'swwe' if f.swwe else 'swwel'}"
        else:
            er, ef = spec.ref_field(r, ref)
            e = {"RW": f"m_rw_{er.name.lower()}[{ef.lsb}]", "RO": f"i_{G.fbase(er, ef)}"}.get(
                ef.kind, f"m_st_{er.name.lower()}[{ef.lsb}]")
        return f"({e})" if f.swwe else f"(!{e})"

    def sw_hit(h, r, f):
        return f"({h} && {m_en(r, f)})" if m_en(r, f) else h

    def field_next(r, f, x):
        """Next value of field f (its bits, in a 32-bit word) of a register with fields the IP
        writes: a write of the register, else a write through an alias that writes f, else the IP's
        write (we, else hwset, else hwclr), else the value it has."""
        M = f.mask
        own = {"RW": act(x, val=M), "RS": act(x, val=M), "W1S": act(x, st=M), "W1T": act(x, tg=M)}[f.kind]
        b = "i_" + G.fbase(r, f)
        hw = x
        if f.hwclr:
            hw = f"({b}_hwclr ? 32'h0 : {hw})"
        if f.hwset:
            hw = f"({b}_hwset ? 32'h{M:08X} : {hw})"
        if f.we:
            hw = f"({b}_we ? ({_ext(f.width, b)} << {f.lsb}) : {hw})"
        e = f"{sw_hit(hits(r), r, f)} ? {own}"
        for al in regs:
            if al.alias and spec.primary(al) is r:
                af = next((g for g in al.fields if g.name.upper() == f.name.upper()), None)
                if af is not None and af.kind != "RO":
                    w = {"RW": act(x, val=M), "W1S": act(x, st=M), "W1C": act(x, cl=M), "W1T": act(x, tg=M)}[af.kind]
                    e += f" : {sw_hit(hits(al), r, f)} ? {w}"
        return f"(({e} : {hw}) & 32'h{M:08X})"

    def flag_src(r, f):
        b = G.fbase(r, f)
        return {"": f"i_{b}", "posedge": f"(i_{b} & ~m_e_{b})", "negedge": f"(~i_{b} & m_e_{b})",
                "bothedge": f"(i_{b} ^ m_e_{b})"}[f.intr_type]

    irq_flags = []    # (register, field, flag expression)
    for r in regs:
        if r.alias:
            continue
        for f in r.fields:
            if f.kind in G.FLAG_KINDS and f.intr_type:
                b = G.fbase(r, f)
                a(f"\treg\t[{f.width-1}:0]\tm_e_{b};")
                a(f"\talways @(posedge S_AXI_ACLK) if (!S_AXI_ARESETN) m_e_{b} <= 0; else m_e_{b} <= i_{b};")
                invariants.append(f"m_e_{b} == e_{b}")
    triggered = [r for r in regs if r.wordwise and (r.wbuffer_trigger or r.rbuffer_trigger)]
    for r in regs:                     # wide / buffered registers: byte by byte, word by word
        if r.wordwise and r not in triggered:
            wide_model(a, r, aw, outs, invariants, model_rd)
    for r in spec.externals:           # external registers: the request and the IP's answer
        ext_model(a, r, aw, outs, invariants, model_rd)
    if spec.externals:
        xs, ws = spec.externals, [r for r in spec.externals if r.mask_of("RW")]
        any_ = lambda pre, rs: "(" + (" || ".join(f"{pre}_{r.name.lower()}" for r in rs) or "1'b0") + ")"
        a("\t// one external access at a time (PeakRDL); responses in order: no write commit while an")
        a("\t// external write waits, no read commit while an external read waits, no external read while an")
        a("\t// external write starts or waits and no external write while an external read starts or waits")
        a("\talways @(*) if (f5_past_valid && S_AXI_ARESETN) begin")
        a(f"\t\tif ({any_('m_xwp', ws)}) assert(!f_wc);")
        a(f"\t\tif ({any_('m_xrp', xs)}) assert(!f_rc);")
        a(f"\t\tif ({any_('m_xwp', ws)} || {any_('m_xwq', ws)}) assert(!{any_('m_xrq', xs)});")
        a(f"\t\tif ({any_('m_xrp', xs)}) assert(!{any_('m_xwq', ws)});")
        a("\tend")
    if spec.has_err:
        resp_model(a, spec, aw)
    for r in regs:
        if r.alias or r.wordwise or r.external:
            continue
        n = r.name.lower()
        hit = hits(r)
        rdhit = f"(f_rc && f_ridx == {aw}'d{r.index})"
        rw_m, pu_m, w1_m = r.mask_of("RW"), r.mask_of("PULSE"), r.mask_of("W1C")
        st_m, sk_m = r.mask_of(*G.STORED_KINDS), r.mask_of(*G.STICKY_KINDS)
        # flags whose clearing write is blocked (swwe / swwel)
        blk = " | ".join(f"({{32{{!{m_en(r, f)}}}}} & 32'h{f.mask:08X})" for f in r.fields if m_en(r, f))
        nb = f" & ~({blk})" if blk else ""
        if rw_m:
            rst = r.reset_value & rw_m
            a(f"\treg\t[31:0]\tm_rw_{n};")
            a("\talways @(posedge S_AXI_ACLK)")
            a(f"\tif (!S_AXI_ARESETN) m_rw_{n} <= 32'h{rst:08X};")
            if has_hw(r, ("RW",)):
                a(f"\telse m_rw_{n} <= " + " | ".join(field_next(r, f, 'm_rw_' + n) for f in r.fields
                                                     if f.kind == "RW" and not f.counter) + ";")
            else:
                a(f"\telse m_rw_{n} <= ({writers(r, 'm_rw_' + n, act('m_rw_' + n, rw_m))}) & 32'h{rw_m:08X};")
            invariants.append(f"m_rw_{n} == r_{n}")
        if st_m:
            rst = r.reset_value & st_m
            rs_m = r.mask_of("RS")
            own = act(f"m_st_{n}", rs_m, r.mask_of("W1S"), 0, r.mask_of("W1T"))
            a(f"\treg\t[31:0]\tm_st_{n};")
            if has_hw(r, G.STORED_KINDS):
                a(f"\twire\t[31:0]\tm_stw_{n} = " + " | ".join(field_next(r, f, 'm_st_' + n) for f in r.fields
                                                              if f.kind in G.STORED_KINDS) + ";")
            else:
                a(f"\twire\t[31:0]\tm_stw_{n} = {writers(r, 'm_st_' + n, own)};")
            a("\talways @(posedge S_AXI_ACLK)")
            a(f"\tif (!S_AXI_ARESETN) m_st_{n} <= 32'h{rst:08X};")
            a(f"\telse m_st_{n} <= (m_stw_{n} | ({rdhit} ? 32'h{rs_m:08X} : 32'h0)) & 32'h{st_m:08X};")
            invariants.append(f"m_st_{n} == s_{n}")
        if sk_m:
            sets = [f"({_ext(f.width, flag_src(r, f))} << {f.lsb})"
                    for f in sorted(r.fields, key=lambda f: f.lsb) if f.kind in G.STICKY_KINDS]
            w0, rc = r.mask_of("W0C"), r.mask_of("RC")
            a(f"\treg\t[31:0]\tm_sk_{n};")
            a("\talways @(posedge S_AXI_ACLK)")
            a(f"\tif (!S_AXI_ARESETN) m_sk_{n} <= 0;")
            a(f"\telse m_sk_{n} <= (m_sk_{n} & ~(({hit} ? (f_wbytes & ~f_wdata & 32'h{w0:08X}{nb}) : 32'h0)"
              f" | ({rdhit} ? 32'h{rc:08X} : 32'h0))) | " + " | ".join(sets) + ";")
            invariants.append(f"m_sk_{n} == k_{n}")
        if pu_m:
            a(f"\treg\t[31:0]\tm_pu_{n};")
            a("\talways @(posedge S_AXI_ACLK)")
            a(f"\tif (!S_AXI_ARESETN) m_pu_{n} <= 0;")
            a(f"\telse m_pu_{n} <= {hit} ? ({_strobed('f_wdata', 'f_wstrb')} & 32'h{pu_m:08X}) : 32'h0;")
            invariants.append(f"m_pu_{n} == p_{n}")
        if w1_m:
            sets = []
            for f in sorted(r.fields, key=lambda f: f.lsb):
                if f.kind == "W1C":
                    sets.append(f"({_ext(f.width, flag_src(r, f))} << {f.lsb})")
            a(f"\twire\t[31:0]\tm_set_{n} = " + " | ".join(sets) + ";")
            a(f"\treg\t[31:0]\tm_w1_{n};")
            a("\talways @(posedge S_AXI_ACLK)")
            a(f"\tif (!S_AXI_ARESETN) m_w1_{n} <= 0;")
            a(f"\telse if {hit} m_w1_{n} <= (m_w1_{n} & ~({_strobed('f_wdata', 'f_wstrb')} & 32'h{w1_m:08X}{nb}))"
              f" | m_set_{n};")
            a(f"\telse m_w1_{n} <= m_w1_{n} | m_set_{n};")
            invariants.append(f"m_w1_{n} == f_{n}")
        for k, on in (("wr", r.wr_strobe), ("rd", r.rd_strobe)):
            if on:
                a(f"\treg\tm_{k}_{n};")
                a("\talways @(posedge S_AXI_ACLK)")
                a(f"\tif (!S_AXI_ARESETN) m_{k}_{n} <= 0;")
                a(f"\telse m_{k}_{n} <= {hit if k == 'wr' else rdhit};")
                outs.append((f"o_{n}_{k}", f"m_{k}_{n}"))
                invariants.append(f"m_{k}_{n} == stb_{n}_{k}")
        # counters: the next count from comparisons (below 0, above the largest value), not from the
        # generator's sign bits; the bus write (RW) / read (RC) in the same clock replaces the count
        for f in sorted(r.fields, key=lambda f: f.lsb):
            if not f.counter:
                continue
            b, w, top = G.fbase(r, f), f.width, (1 << f.width) - 1
            sw = hit if f.kind == "RW" else rdhit
            up = f"(i_{b}_incr ? 40'd{f.incr_step} : 40'd0)" if f.counts_up else "40'd0"
            dn = f"(i_{b}_decr ? 40'd{f.decrvalue} : 40'd0)" if f.counts_down else "40'd0"
            a(f"\treg\t[{w - 1}:0]\tm_c_{b};")
            a(f"\twire\t[39:0]\tm_cur_{b} = {{ {40 - w}'d0, m_c_{b} }};")
            a(f"\twire\tm_under_{b} = (m_cur_{b} + {up}) < {dn};")
            a(f"\twire\tm_over_{b} = !m_under_{b} && (m_cur_{b} + {up} - {dn}) > 40'd{top};")
            a(f"\twire\t[39:0]\tm_raw_{b} = m_cur_{b} + {up} - {dn};")
            if f.kind == "RW":
                a(f"\twire\t[31:0]\tm_cw_{b} = ((({_ext(w, 'm_c_' + b)} << {f.lsb}) & ~f_wbytes)"
                  f" | (f_wdata & f_wbytes)) >> {f.lsb};")
            swv = f"m_cw_{b}[{w - 1}:0]" if f.kind == "RW" else f"{w}'d0"
            unv = f"{w}'d0" if f.decrsaturate else f"m_raw_{b}[{w - 1}:0]"
            ovv = f"{w}'d{top}" if f.incrsaturate else f"m_raw_{b}[{w - 1}:0]"
            a("\talways @(posedge S_AXI_ACLK)")
            a(f"\tif (!S_AXI_ARESETN) m_c_{b} <= {w}'d{f.reset};")
            a(f"\telse m_c_{b} <= {sw} ? {swv} : m_under_{b} ? {unv} : m_over_{b} ? {ovv} : m_raw_{b}[{w - 1}:0];")
            invariants.append(f"m_c_{b} == c_{b}")
            for k, cond in (("overflow", f"m_over_{b}"), ("underflow", f"m_under_{b}")):
                if getattr(f, k):
                    a(f"\treg\tm_{k}_{b};")
                    a(f"\talways @(posedge S_AXI_ACLK) if (!S_AXI_ARESETN) m_{k}_{b} <= 0;"
                      f" else m_{k}_{b} <= !{sw} && {cond};")
                    outs.append((f"o_{b}_{k}", f"m_{k}_{b}"))
                    invariants.append(f"m_{k}_{b} == stb_{b}_{k}")
            if f.incrthreshold is not None:
                outs.append((f"o_{b}_incrthreshold", f"(m_cur_{b} >= 40'd{f.incrthreshold})"))
            if f.decrthreshold is not None:
                outs.append((f"o_{b}_decrthreshold", f"(m_cur_{b} <= 40'd{f.decrthreshold})"))
        parts = []
        for f in sorted(r.fields, key=lambda f: f.lsb):
            b = G.fbase(r, f)
            if f.counter:
                outs.append((f"o_{b}", f"m_c_{b}"))
                parts.append((f, f"m_c_{b}"))
            elif f.kind in G.STORED_KINDS:
                outs.append((f"o_{b}", f"m_st_{n}{_bits(f)}"))
                parts.append((f, f"m_st_{n}{_bits(f)}"))
            elif f.kind in G.STICKY_KINDS:
                parts.append((f, f"m_sk_{n}{_bits(f)}"))
                if f.irq:
                    irq_flags.append((r, f, f"m_sk_{n}{_bits(f)}"))
            elif f.kind == "RW":
                outs.append((f"o_{b}", f"m_rw_{n}{_bits(f)}"))
                parts.append((f, f"m_rw_{n}{_bits(f)}"))
            elif f.kind == "PULSE":
                outs.append((f"o_{b}", f"m_pu_{n}{_bits(f)}"))
            elif f.kind == "W1C":
                parts.append((f, f"m_w1_{n}{_bits(f)}"))
                if f.irq:
                    irq_flags.append((r, f, f"m_w1_{n}{_bits(f)}"))
            elif f.kind == "RO":
                if f.sync:
                    a(f"\treg\t[{f.width-1}:0]\tm_s1_{b} = 0, m_s2_{b} = 0;")
                    a(f"\talways @(posedge S_AXI_ACLK) {{ m_s2_{b}, m_s1_{b} }} <= {{ m_s1_{b}, i_{b} }};")
                    parts.append((f, f"m_s2_{b}"))
                    invariants.append(f"m_s1_{b} == s1_{b} && m_s2_{b} == s2_{b}")
                else:
                    parts.append((f, f"i_{b}"))
            elif f.kind == "CONST":
                parts.append((f, f"{f.width}'h{f.reset & ((1 << f.width) - 1):X}"))
            if f.kind in G.FLAG_KINDS and f.hw == "rw":
                outs.append((f"o_{b}", parts[-1][1]))
            # swmod: a write of the field (register or an alias writing it, a byte of it strobed), or a
            # read that changes it; swacc: any read or write of the field (register or alias)
            for k, on in (("swmod", f.swmod), ("swacc", f.swacc)):
                if not on:
                    continue
                c = []
                if f.kind not in ("RO", "RC"):      # a write of a field the bus can write (a blocked one is none)
                    c.append(f"({sw_hit(hit, r, f)} && {lanes(f)})")
                for al in regs:
                    if al.alias and spec.primary(al) is r:
                        af = next((g for g in al.fields if g.name.upper() == f.name.upper()), None)
                        if af is not None and (af.kind != "RO"):
                            c.append(f"({sw_hit(hits(al), r, f)} && {lanes(f)})")
                        if af is not None and k == "swacc":
                            c.append(f"(f_rc && f_ridx == {aw}'d{al.index})")
                if k == "swacc" or f.kind in ("RC", "RS"):
                    c.append(rdhit)
                a(f"\treg\tm_{k}_{b};")
                a("\talways @(posedge S_AXI_ACLK)")
                a(f"\tif (!S_AXI_ARESETN) m_{k}_{b} <= 0;")
                a(f"\telse m_{k}_{b} <= " + " || ".join(c) + ";")
                outs.append((f"o_{b}_{k}", f"m_{k}_{b}"))
                invariants.append(f"m_{k}_{b} == stb_{b}_{k}")
        model_rd[r.name] = " | ".join(f"({_ext(f.width, e)} << {f.lsb})" for f, e in parts) \
            if parts else "32'h0"
        for f, e in parts:
            part[(r.name.upper(), f.name.upper())] = e
    for r, f, v in irq_flags:          # enable / mask gate a flag's interrupt
        ref = f.irq_enable or f.irq_mask
        if not ref:
            irq.append(f"(|{v})")
            continue
        rr, rf = spec.ref_field(r, ref)
        g = part[(rr.name.upper(), rf.name.upper())]
        irq.append(f"(|({v} & {g}))" if f.irq_enable else f"(|({v} & ~{g}))")
    for al in regs:                    # an alias reads the primary's fields
        if al.alias:
            p = spec.primary(al).name.upper()
            ps = [(f, part[(p, f.name.upper())]) for f in al.fields if (p, f.name.upper()) in part]
            model_rd[al.name] = " | ".join(f"({_ext(f.width, e)} << {f.lsb})" for f, e in ps) if ps else "32'h0"
            for k, on in (("wr", al.wr_strobe), ("rd", al.rd_strobe)):
                if on:
                    n = al.name.lower()
                    a(f"\treg\tm_{k}_{n};")
                    a("\talways @(posedge S_AXI_ACLK)")
                    a(f"\tif (!S_AXI_ARESETN) m_{k}_{n} <= 0;")
                    hit = f"(f_{'w' if k == 'wr' else 'r'}c && f_{'w' if k == 'wr' else 'r'}idx == {aw}'d{al.index})"
                    a(f"\telse m_{k}_{n} <= {hit};")
                    outs.append((f"o_{n}_{k}", f"m_{k}_{n}"))
    if irq:
        outs.append(("o_irq", " | ".join(irq)))
    for r in triggered:                # after the models of the fields their triggers name
        wide_model(a, r, aw, outs, invariants, model_rd, spec)
    a("")
    a("\t// expected read data, taken at the read commit")
    a("\treg\t[31:0]\tm_rdata;")
    a("\talways @(posedge S_AXI_ACLK) begin")
    a("\tif (f_rc)")
    a(f"\t\tcase (f_ridx)")
    for r in regs:
        for k in range(r.words):
            a(f"\t\t{aw}'d{r.index + k}:\tm_rdata <= {model_rd[(r.name, k)] if r.wordwise else model_rd[r.name]};")
    a("\t\tdefault:\tm_rdata <= 32'h0;")
    a("\t\tendcase")
    for r in spec.externals:           # external read data: with the ack
        n = r.name.lower()
        a(f"\tif (i_{n}_rd_ack && (m_xrq_{n} || m_xrp_{n})) m_rdata <= i_{n}_rd_data & 32'h{r.mask_of('RW', 'RO'):08X};")
    a("\tend")
    a("")
    a("\talways @(*) if (f5_past_valid && S_AXI_ARESETN) begin")
    a("\t\tif (S_AXI_RVALID) assert(S_AXI_RDATA == m_rdata);")
    a("\t\tif (OPT_LOWPOWER && !S_AXI_RVALID) assert(S_AXI_RDATA == 0);")
    a("\tend")
    a("\talways @(*) if (f5_past_valid) begin")
    for port, e in outs:
        a(f"\t\tassert({port} == ({e}));")
    a("\tend")
    a("")
    a("\t// induction invariants: the model state is the state of the generated registers")
    a("\t// (names of axilgen's register section; they only help the induction step close, the")
    a("\t// checks above are on the ports)")
    a("\talways @(*) if (f5_past_valid) begin")
    for line in invariants:
        a(f"\t\tassert({line});")
    a("\t\tif (S_AXI_RVALID) assert(axil_read_data == m_rdata);")
    a("\tend")
    a("")
    a("\t// cover: a write and a read of every register")
    a("\talways @(posedge S_AXI_ACLK) if (S_AXI_ARESETN) begin")
    for r in regs:
        for k in range(r.words):
            a(f"\t\tcover(f_wc && f_widx == {aw}'d{r.index + k});")
            a(f"\t\tcover(f_rc && f_ridx == {aw}'d{r.index + k});")
    a("\tend")
    a("`endif")
    return "\n".join(L) + "\n"


def instrumented(spec: ModuleSpec, text=None):
    """The generated slave with the V5 harness added at the end of its FORMAL section, which stays
    as generated (ZipCPU's faxil_slave instance and its invariants are checked too)."""
    t = text if text is not None else G.gen_verilog(spec)
    i = t.index("`ifdef\tFORMAL")
    j = t.rindex("`endif", i, t.rindex("endmodule"))
    return t[:j] + harness(spec) + t[j:]


def sby_text(spec, skid, lowpower, addr_w, depth, mode):
    m = spec.module
    files = [f"{m}.v", "faxil_slave_props.v", "faxil_slave.v", "skidbuffer.v"]
    return "\n".join([
        "[options]", f"mode {mode}", f"depth {depth}", "",
        "[engines]", "smtbmc yices", "",
        "[script]",
        "read_verilog skidbuffer.v",
        "read_verilog -formal faxil_slave_props.v",
        "read_verilog -formal faxil_slave.v",
        f"read_verilog -formal -DAXIL_V5 {m}.v",
        f"chparam -set OPT_SKIDBUFFER {skid} -set OPT_LOWPOWER {lowpower} "
        f"-set C_AXI_ADDR_WIDTH {addr_w} {m}",
        f"prep -top {m}", "",
        "[files]"] + [f for f in files] + [""])


def check(spec: ModuleSpec, skid=0, lowpower=0, extra_aw=0, depth=DEPTH, mode="prove",
          text=None, timeout=900, keep=None):
    """Run V5 for one register map and parameter set. text: generated Verilog to use instead of
    gen_verilog's (mutation tests). Returns dict(ok, status, seconds, log)."""
    d = tempfile.mkdtemp(prefix="axilgen_v5_")
    try:
        with open(os.path.join(d, spec.module + ".v"), "w") as fh:
            fh.write(instrumented(spec, text))
        shutil.copy(PROPS, d)
        shutil.copy(WB2AXIP_SLAVE, d)
        shutil.copy(SKID, d)
        with open(os.path.join(d, "v5.sby"), "w") as fh:
            fh.write(sby_text(spec, skid, lowpower, spec.min_addr_width + extra_aw, depth, mode))
        t = time.time()
        try:
            p = subprocess.run(["sby", "-f", "v5.sby"], cwd=d, capture_output=True, text=True,
                               timeout=timeout)
            log = p.stdout + p.stderr
        except subprocess.TimeoutExpired as e:
            log = (e.stdout or b"").decode() if isinstance(e.stdout, bytes) else (e.stdout or "")
            log += "\nTIMEOUT"
        status = "PASS" if re.search(r"DONE \(PASS", log) else \
            "FAIL" if re.search(r"DONE \(FAIL", log) else "ERROR"
        return {"ok": status == "PASS", "status": status, "seconds": time.time() - t, "log": log}
    finally:
        if keep:
            shutil.rmtree(keep, ignore_errors=True)
            shutil.copytree(d, keep)
        shutil.rmtree(d, ignore_errors=True)


def label(skid, lowpower, extra_aw):
    return f"OPT_SKIDBUFFER={skid} OPT_LOWPOWER={lowpower} +{extra_aw} address bits"


def main(argv):
    names = argv or list(SPECS)
    bad = 0
    for name in names:
        for skid, lp, ex in MATRIX:
            r = check(SPECS[name], skid, lp, ex)
            print(f"{name} {label(skid, lp, ex)}: {r['status']} ({r['seconds']:.0f} s)", flush=True)
            if not r["ok"]:
                bad += 1
                print("\n".join(l for l in r["log"].splitlines() if "Assert" in l or "assert" in l
                                or "ERROR" in l or "failed" in l)[-3000:])
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
