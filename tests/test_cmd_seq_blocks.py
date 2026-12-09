"""cmd_seq block editor: the blocks, the project blocks made from the address map, the program
generated from them (run on the reference model, hdl/cmd_seq/verif/seqmodel.py) and the Blocks
tab of the cmd_seq interface."""

import itertools
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
IFACE = os.path.join(ROOT, "interfaces", "cmd_seq")
sys.path.insert(0, IFACE)
sys.path.insert(1, os.path.join(ROOT, "interfaces", "sdk"))
sys.path.insert(2, os.path.join(ROOT, "hdl", "cmd_seq", "verif"))
import blocks as B  # noqa: E402
import seq_core as S  # noqa: E402
import seqmodel as M  # noqa: E402
from tests.test_cmd_seq_studio import seq_bridge  # noqa: E402,F401  (fixture)

M32 = 0xFFFFFFFF

# a sequencer SEQ with one IP under it (RAM of the model: IP select 1) and one beside it
ENTRIES = [
    {"name": "SEQ", "kind": "cmd_seq", "ip": "cmd_seq", "base": 0x00000000, "parent": "", "registers": [
        {"name": "CTRL", "offset": "0x08", "access": "RW", "fields": []}]},
    {"name": "DEV", "kind": "ip", "ip": "dev", "base": 0x00010000, "parent": "SEQ", "registers": [
        {"name": "CTRL", "offset": "0x00", "access": "RW", "fields": [
            {"name": "EN", "lsb": 0, "width": 1},
            {"name": "MODE", "lsb": 4, "width": 3, "values": [
                {"value": "0x0", "read": "off"}, {"value": "0x5", "write": "fast"}]},
            {"name": "DIV", "lsb": 16, "width": 16}]},
        {"name": "STAT", "offset": "0x04", "access": "RO", "fields": [{"name": "READY", "lsb": 2, "width": 1}]},
        {"name": "DATA", "offset": "0x08", "access": "RW", "fields": []}]},
    {"name": "ADC", "kind": "external", "ip": "", "base": 0x00020000, "parent": "SEQ", "registers": []},
    {"name": "OTHER", "kind": "ip", "ip": "dev", "base": 0x00030000, "parent": "", "registers": [
        {"name": "CTRL", "offset": "0x00", "access": "RW", "fields": []}]},
]
PMAP = B.ProjectMap(ENTRIES, "SEQ")
SYMS = S.symbols(ENTRIES)


def program(*blocks, subs=()):
    ws = B.Workspace([B.Script(0, 0, [B.Block("start"), *blocks])])
    for name, body in subs:
        ws.scripts.append(B.Script(300, 0, [B.Block("sub", {"name": name}), *body]))
    return ws


def run(ws, ram=None, max_steps=100000):
    prog_ = B.generate(ws, PMAP)
    assert prog_.errors == [], prog_.messages()
    prog, entry, _ = S.assemble(prog_.text, 9, 8, SYMS)
    m = M.Seq(9, 8)
    for i, v in (ram or {}).items():
        m.bus.ram[1][i] = v
    m.load(prog)
    assert m.run(entry, max_steps=max_steps) == "DONE", prog_.text
    return m


def blk(kind, **params):
    body = params.pop("body", [])
    body2 = params.pop("body2", [])
    return B.Block(kind, params, body, body2)


# ---------------------------------------------------------------- project map
def test_project_map_reaches_the_slaves_under_the_sequencer():
    assert [i.name for i in PMAP.instances] == ["DEV", "ADC"]           # not SEQ itself, not OTHER
    assert set(PMAP.registers) == {"DEV.CTRL", "DEV.STAT", "DEV.DATA"}
    r, f = PMAP.fields["DEV.CTRL.MODE"]
    assert r.addr == 0x00010000 and r.sym == "DEV_CTRL" and f.mask == 0x70
    assert f.values == [("off", 0), ("fast", 5)] and f.value_of("FAST") == 5 and f.value_of("0b11") == 3
    assert not PMAP.registers["DEV.STAT"].writable and PMAP.registers["DEV.STAT"].readable
    # outside a project (no own entry): every IP but the sequencers
    assert {i.name for i in B.ProjectMap(ENTRIES, "nobody").instances} == {"DEV", "ADC", "OTHER"}


def test_palette_has_project_blocks_per_ip():
    pal = dict(B.palette(PMAP))
    proj = pal["project"]
    # one section per register, with its blocks and the blocks of each of its bit fields
    subs = [it[3] for it in proj if isinstance(it, tuple) and it[0] == "sub"]
    assert subs == ["CTRL", "STAT", "DATA"]
    blocks = [b for b in proj if isinstance(b, B.Block)]
    fld = ["p_setf", "p_getf", "p_waitf", "p_iff"]
    assert [b.kind for b in blocks] == (["p_write", "p_writef", "p_read", "p_readd"] + fld * 3
                                        + ["p_read", "p_readd", "p_getf", "p_waitf", "p_iff"]
                                        + ["p_write", "p_read", "p_readd"])
    assert blocks[0].params == {"addr": "DEV.CTRL", "val": "0x00000000"}     # reset value, register type
    assert blocks[1].params == {"addr": "DEV.CTRL", "f:EN": "false", "f:MODE": "off", "f:DIV": "0x0000"}
    setf = {b.params["field"]: b.params["fval"] for b in blocks if b.kind == "p_setf"}
    assert setf == {"DEV.CTRL.EN": "false", "DEV.CTRL.MODE": "off", "DEV.CTRL.DIV": "0x0000"}
    assert next(b for b in blocks if b.kind == "p_waitf").params == {"field": "DEV.CTRL.EN", "op": "eq", "fval": "true"}
    # one register, one kind of block
    only = [b.kind for b in B.project_blocks(PMAP, "DEV", "CTRL", "write") if isinstance(b, B.Block)]
    assert only == ["p_write", "p_writef", "p_setf", "p_setf", "p_setf"]
    assert [b.kind for b in B.project_blocks(PMAP, "DEV", "STAT", "write") if isinstance(b, B.Block)] == []
    # the palette of another IP; an IP without registers has no blocks
    pal2 = dict(B.palette(B.ProjectMap(ENTRIES, "nobody"), "OTHER"))
    assert all(b.params.get("addr", "OTHER").startswith("OTHER") for b in pal2["project"] if isinstance(b, B.Block))
    # every category has blocks and every block kind is in the palette
    shown = {b.kind for items in pal.values() for b in items if isinstance(b, B.Block)}
    assert shown == set(B.SPECS)
    assert dict(B.palette(B.ProjectMap()))["project"][0][0] == "header"


def test_write_fields_block():
    """'write fields of': one write; constants merged; keep reads the register first."""
    b = B.Block("p_writef", {"addr": "DEV.CTRL"})
    B.fill_fields(b, PMAP)
    b.params.update({"f:EN": "true", "f:MODE": "fast", "f:DIV": "0x0012"})
    word = B.fields_word(b, PMAP)
    r = PMAP.registers["DEV.CTRL"]
    en, mode, div = (PMAP.fields[f"DEV.CTRL.{n}"][1] for n in ("EN", "MODE", "DIV"))
    assert word == (1 << en.lsb) | (5 << mode.lsb) | (0x12 << div.lsb) | (r.reset & ~(en.mask | mode.mask | div.mask))
    p = B.generate(program(b), PMAP)
    assert not p.errors and f"LDI   R14, 0x{word:08X}" in p.text and "WR    [DEV_CTRL], R14" in p.text
    assert "RD    R14" not in p.text
    # keep: read, clear the written fields, or in the constants
    b.params["f:MODE"] = "keep"
    p = B.generate(program(b), PMAP)
    assert "RD    R14, [DEV_CTRL]" in p.text and f"AND   R14, 0x{~(en.mask | div.mask) & 0xFFFFFFFF:08X}" in p.text
    assert B.fields_word(b, PMAP) is None
    # a register as a field value
    b.params["f:DIV"] = "R3"
    p = B.generate(program(b), PMAP)
    assert "MOV   R15, R3" in p.text and f"AND   R15, 0x{div.mask:08X}" in p.text and not p.errors
    # everything kept: an error on the block
    for k in ("f:EN", "f:DIV"):
        b.params[k] = "keep"
    assert B.generate(program(b), PMAP).errors[0][0] == b.id
    # split into single field writes; a disabled block stays out of the program
    b.params.update({"f:EN": "true", "f:DIV": "3"})
    assert [(x.kind, x.params["field"]) for x in B.split_fields(b, PMAP)] == [("p_setf", "DEV.CTRL.EN"), ("p_setf", "DEV.CTRL.DIV")]
    b.params[B.OFF] = True
    p = B.generate(program(b), PMAP)
    assert "WR" not in p.text and "(disabled)" in p.text and not p.errors
    # bool and value-meaning fields are chosen from a menu
    assert B.value_menu(B.Block("p_setf", {"field": "DEV.CTRL.EN"}), "fval", PMAP)
    assert B.value_menu(b, "f:MODE", PMAP) and not B.value_menu(b, "f:DIV", PMAP)


# ---------------------------------------------------------------- model
def test_workspace_round_trip_and_editing():
    ws = B.starter_workspace()
    again = B.Workspace.loads(ws.dumps())
    assert again.to_dict() == ws.to_dict()
    main = ws.scripts[0].blocks
    rep = main[2]
    assert rep.kind == "repeat" and len(rep.body) == 2
    # dragging the repeat block takes the blocks under it along
    stack = ws.detach(rep.id)
    assert [b.kind for b in stack] == ["repeat", "end"] and len(main) == 2
    # a stack ending in a cap block cannot go in the middle; a hat never goes into a stack
    assert not ws.can_insert(stack, main, 1)
    assert ws.can_insert(stack, main, 2)
    assert not ws.can_insert([B.Block("start")], main, 2)
    assert not ws.can_insert([B.Block("wait")], main, 0)             # nothing above a hat
    end = main + stack
    assert not ws.can_insert([B.Block("wait")], end, len(end))       # nothing after END
    assert ws.insert(stack, main, 2) and [b.kind for b in main] == ["start", "set", "repeat", "end"]
    # delete one block: the blocks under it move up, the inner blocks go with it
    ws.delete(rep.id)
    assert [b.kind for b in main] == ["start", "set", "end"]
    # a stack taken off whole leaves no empty script behind
    ws.add_script([B.Block("wait")], 10, 10)
    ws.detach(ws.scripts[1].blocks[0].id)
    assert len(ws.scripts) == 1
    with pytest.raises(ValueError):
        B.Workspace.loads('{"format": "something else"}')


def test_generated_program_shows_its_blocks():
    ws = B.starter_workspace()
    p = B.generate(ws, PMAP)
    text = p.text
    assert "; repeat 10 times" in text and "LOOP" in text and text.rstrip().endswith("END")
    loop_line = next(i for i, (t, _) in enumerate(p.lines, 1) if "LOOP" in t)
    assert p.block_of_line(loop_line) == ws.scripts[0].blocks[2].id
    # loose scripts are not part of the program
    ws.add_script([B.Block("snap")], 400, 0)
    assert "SNAP" not in B.generate(ws, PMAP).text


# ---------------------------------------------------------------- generated programs on the model
def test_loops_and_registers():
    m = run(program(
        blk("set", reg="R1", val="0"), blk("set", reg="R2", val="3"),
        blk("repeat", n="4", body=[blk("repeat", n="R2", body=[blk("alu", reg="R1", op="ADD", val="1")])]),
        blk("std", d="0", val="R1"),
        blk("repeat", n="R5", body=[blk("alu", reg="R1", op="ADD", val="100")]),      # R5 = 0: never
        blk("repeat", n="0", body=[blk("alu", reg="R1", op="ADD", val="100")]),
        blk("std", d="1", val="R1"),
        blk("set", reg="R3", val="1"),
        blk("while", a="R3", op="lt", b="1000", body=[blk("alu", reg="R3", op="SHL", val="1")]),
        blk("std", d="2", val="R3"),
        blk("set", reg="R4", val="50"),
        blk("until", a="R4", op="le", b="7", body=[blk("alu", reg="R4", op="SUB", val="9")]),
        blk("std", d="3", val="R4"),
        blk("std", d="4", val="0x1234"),
        blk("set", reg="R6", val="5"), blk("std", d="2+R6", val="R6"),
        blk("ldd", reg="R7", d="7"), blk("alu", reg="R7", op="XOR", val="0xFF"), blk("std", d="8", val="R7")))
    d = m.dmem[0]
    assert d[0] == 12 and d[1] == 12 and d[2] == 1024 and d[3] == 5 and d[4] == 0x1234 and d[7] == 5 and d[8] == 0xFA


OPS = [op for _, op in B.CMP_OPS]
PY = {"eq": lambda a, b: a == b, "ne": lambda a, b: a != b,
      "lt": lambda a, b: s32(a) < s32(b), "ge": lambda a, b: s32(a) >= s32(b),
      "gt": lambda a, b: s32(a) > s32(b), "le": lambda a, b: s32(a) <= s32(b),
      "lo": lambda a, b: a < b, "hs": lambda a, b: a >= b, "hi": lambda a, b: a > b, "ls": lambda a, b: a <= b}


def s32(v):
    return v - (1 << 32) if v & 0x80000000 else v


def test_every_comparison_in_if_else():
    values = [0, 1, 5, 0x7FFFFFFF, 0x80000000, M32]
    cases = list(itertools.product(OPS, values, values))
    blocks = [blk("set", reg="R2", val="0")]
    for i, (op, a, b) in enumerate(cases):
        blocks += [blk("set", reg="R1", val=hex(a)), blk("set", reg="R3", val=hex(b)),
                   blk("ifelse", a="R1", op=op, b="R3" if i % 2 else hex(b),
                       body=[blk("set", reg="R4", val="1")], body2=[blk("set", reg="R4", val="2")]),
                   blk("set", reg="R5", val=str(i % 40)), blk("std", d="R5", val="R4")]
        if i % 40 == 39 or i == len(cases) - 1:
            # 40 comparisons fit in I-mem: check this batch, then start the next program
            m = run(program(*blocks))
            for j in range(i - i % 40, i + 1):
                op_, a_, b_ = cases[j]
                assert m.dmem[0][j % 40] == (1 if PY[op_](a_, b_) else 2), (op_, hex(a_), hex(b_))
            blocks = [blk("set", reg="R2", val="0")]


def test_if_and_constants_and_subroutines():
    m = run(program(
        blk("const", name="LIMIT", num="7"),
        blk("set", reg="R1", val="LIMIT"),
        blk("if", a="R1", op="eq", b="LIMIT", body=[blk("call", name="inc")]),
        blk("if", a="LIMIT", op="gt", b="100", body=[blk("call", name="inc")]),
        blk("std", d="0", val="R1"),
        subs=[("inc", [blk("alu", reg="R1", op="ADD", val="1"),
                       blk("repeat", n="2", body=[blk("alu", reg="R1", op="ADD", val="10")])])]))
    assert m.dmem[0][0] == 28
    # the subroutine's loop counter is not the caller's
    m = run(program(
        blk("set", reg="R1", val="0"),
        blk("repeat", n="3", body=[blk("call", name="twice")]),
        blk("std", d="0", val="R1"),
        subs=[("twice", [blk("repeat", n="2", body=[blk("alu", reg="R1", op="ADD", val="1")])])]))
    assert m.dmem[0][0] == 6


def test_project_blocks_on_the_bus():
    ram = {0: 0xABCD_0F0F, 1: 0b100}                 # DEV.CTRL, DEV.STAT (READY = 1)
    m = run(program(
        blk("p_setf", field="DEV.CTRL.MODE", fval="fast"),       # read-modify-write, other bits kept
        blk("p_setf", field="DEV.CTRL.EN", fval="0"),
        blk("set", reg="R2", val="0x1234"),
        blk("p_setf", field="DEV.CTRL.DIV", fval="R2"),
        blk("p_getf", reg="R3", field="DEV.CTRL.MODE"),
        blk("std", d="0", val="R3"),
        blk("p_waitf", field="DEV.STAT.READY", op="eq", fval="1"),
        blk("p_iff", field="DEV.STAT.READY", op="ne", fval="0", body=[blk("p_write", addr="DEV.DATA", val="0x55")]),
        blk("p_iff", field="DEV.CTRL.MODE", op="eq", fval="off", body=[blk("p_write", addr="DEV.DATA", val="0x66")]),
        blk("p_read", addr="DEV.CTRL", reg="R4"), blk("std", d="1", val="R4"),
        blk("p_readd", addr="DEV.DATA", d="2"),
        blk("wr", addr="DEV_BASE+12", val="R4"),
        blk("set", reg="R8", val="DEV_BASE"),
        blk("rdr", base="R8", off="12", reg="R5"), blk("std", d="3", val="R5"),
        blk("wrr", base="R8", off="16", val="7"), blk("rdd", addr="0x00010010", d="4")), ram)
    ctrl = (0xABCD_0F0F & ~0x70 | 0x50) & ~1
    ctrl = (ctrl & 0xFFFF) | (0x1234 << 16)
    d = m.dmem[0]
    assert m.bus.ram[1][0] == ctrl and d[0] == 5 and d[1] == ctrl
    assert m.bus.ram[1][2] == 0x55 and d[2] == 0x55 and d[3] == ctrl and d[4] == 7


def test_events_timing_and_end_blocks():
    p = B.generate(program(blk("snap"), blk("sev", ev="3"), blk("irq"), blk("fence"), blk("nop"),
                           blk("wait", val="10"), blk("note", text="hello"), blk("asm", text="NOP @5"),
                           blk("kill", code="0x42")), PMAP)
    assert p.errors == []
    text = p.text
    for line in ("SNAP", "SEV   3", "IRQ", "FENCE", "WAIT  10", "; hello", "NOP @5", "KILL  0x42"):
        assert line in text, line
    t = B.generate(program(blk("tmr", reg="R1"), blk("waitt", val="R1")), PMAP).text      # TMR is not modelled
    assert "TMR   R1" in t and "WAITT R1" in t
    assert not text.rstrip().endswith("END")                   # KILL ends the program
    prog, _, _ = S.assemble(text, 9, 8, SYMS)
    m = M.Seq(9, 8)
    m.load(prog)
    assert m.run() == "ERROR" and m.err_code == 0x42 and m.ev_count[3] == 1 and m.irq_stat & 4
    p = B.generate(program(blk("every", n="1000", body=[blk("p_write", addr="DEV.DATA", val="R1")])), PMAP)
    assert "TMR   R13" in p.text and "WAITT R13" in p.text and not p.text.rstrip().endswith("END")
    p = B.generate(program(blk("label", name="top"), blk("goto", name="top")), PMAP)
    assert "top:" in p.text and "JMP   top" in p.text


def test_errors_point_at_their_blocks():
    bad_reg = blk("set", reg="X9", val="1")
    bad_field = blk("p_setf", field="DEV.CTRL.NOPE", fval="1")
    too_big = blk("p_setf", field="DEV.CTRL.EN", fval="2")
    other_ip = blk("p_write", addr="OTHER.CTRL", val="1")
    no_sub = blk("call", name="missing")
    bad_kill = blk("kill", code="3")
    ws = program(bad_reg, bad_field, too_big, other_ip, no_sub, bad_kill)
    p = B.generate(ws, PMAP)
    got = {bid for bid, _m, _a in p.errors}
    assert got == {b.id for b in (bad_reg, bad_field, too_big, other_ip, no_sub, bad_kill)}
    msgs = dict(p.messages())
    assert "not in the address map" in msgs[other_ip.id] and "does not fit" in msgs[too_big.id]
    assert "no 'when the program starts' block" in dict(B.generate(B.Workspace(), PMAP).messages())[None]
    # all counters taken
    ws = program(blk("repeat", n="2", body=[blk("set", reg=f"R{i}", val="0") for i in range(1, 14)]))
    assert any("no free register" in t for _b, t in B.generate(ws, PMAP).messages())
    # an explicit counter register
    p = B.generate(program(blk("repeat", n="2", cnt="R9", body=[blk("nop")])), PMAP)
    assert "LOOP  R9" in p.text


# ---------------------------------------------------------------- the Blocks tab
@pytest.fixture
def tab(qapp):
    import look
    import blocks_ui
    look.use_language("en")
    t = blocks_ui.BlocksTab()
    t.set_map(ENTRIES, "SEQ")
    yield t
    t.deleteLater()


def test_tab_palette_canvas_and_history(qapp, tab, tmp_path):
    from PySide6.QtCore import QPointF
    import blocks_ui
    assert tab.palette.items_ and "project" in tab.palette.sections
    assert tab.asm_ok and "LOOP" in tab.code.toPlainText()
    ws = tab.canvas.ws
    main = ws.scripts[0]
    end = main.blocks[-1]
    # drop a project block from the palette just above END: it snaps into the stack
    src = next(i.block for i in tab.palette.items_ if i.block.kind == "p_write")
    end_item = tab.canvas.items_[end.id]
    stack = [src.copy()]
    tab.canvas.drop_stack(stack, end_item.scenePos() + QPointF(5, 4), 40)
    tab.canvas.render()
    tab.canvas.changed.emit()
    assert [b.kind for b in main.blocks][-2:] == ["p_write", "end"]
    assert "WR    [DEV_CTRL], R15" in tab.code.toPlainText() and tab.asm_ok
    # dropped far away: a loose script (not in the program)
    tab.canvas.drop_stack([B.Block("snap")], QPointF(900, 900), 40)
    tab.canvas.render()
    tab.canvas.changed.emit()
    assert len(ws.scripts) == 2 and "SNAP" not in tab.code.toPlainText()
    assert tab.canvas.items_[ws.scripts[1].blocks[0].id].opacity() < 1
    # an input: wrong value -> the block is marked, the program is not usable
    w = main.blocks[-2]
    tab.canvas.set_param(w, "val", "R99")
    assert not tab.asm_ok and tab.canvas.items_[w.id].error and tab.err_list.count() == 1
    tab.canvas.set_param(w, "val", "0xC6")
    assert tab.asm_ok and not tab.canvas.items_[w.id].error
    # the input menus come from the address map
    menu = tab.slot_menu(w, "addr", tab)
    assert [a.data() for a in menu.actions() if a.data()] == ["DEV.CTRL", "DEV.DATA"]   # STAT is read-only
    fm = tab.slot_menu(B.Block("p_getf", {"field": "DEV.CTRL.EN"}), "field", tab)
    assert [a.data() for a in fm.actions() if a.data()] == ["DEV.CTRL.EN", "DEV.CTRL.MODE", "DEV.CTRL.DIV",
                                                            "DEV.STAT.READY"]
    f = B.Block("p_setf", {"field": "DEV.CTRL.MODE"})
    assert [a.data() for a in tab.slot_menu(f, "fval", tab).actions() if a.data()][:2] == ["off", "fast"]
    f.params["fval:fmt"] = "bin"
    assert [a.data() for a in tab.slot_menu(f, "fval", tab).actions() if a.data()][:2] == ["0b000", "0b101"]
    assert "DEV_CTRL" in tab.completions(w, "val") and "R1" in tab.completions(w, "val")
    # undo / redo
    n = len(tab.history)
    tab.undo()
    assert tab.canvas.ws.scripts[0].blocks[-2].params["val"] == "R99"
    tab.redo()
    assert tab.canvas.ws.scripts[0].blocks[-2].params["val"] == "0xC6" and len(tab.history) == n
    # save / open
    path = str(tmp_path / "demo.seqblocks.json")
    tab.path = path
    assert tab.save() and not tab.modified and tab.program_path() == str(tmp_path / "demo.s")
    text = tab.code.toPlainText()
    tab.set_workspace(B.starter_workspace())
    assert tab.open_path(path) and tab.code.toPlainText() == text
    # the dragged stack picture and the Delete key
    pix, _r, h = blocks_ui.stack_pixmap(tab.canvas.ws.scripts[0].blocks[1:], tab.canvas.font_)
    assert not pix.isNull() and h > 100
    tab.canvas.select(tab.canvas.ws.scripts[0].blocks[1].id)
    from PySide6.QtGui import QKeyEvent
    from PySide6.QtCore import QEvent, Qt
    tab.canvas.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Delete, Qt.KeyboardModifier.NoModifier))
    assert tab.canvas.ws.scripts[0].blocks[1].kind == "repeat"


def test_tab_text_editor_commits(qapp, tab):
    b = tab.canvas.ws.scripts[0].blocks[1]                 # set R1 to 0
    item = tab.canvas.items_[b.id]
    tab.canvas.text_editor(b, "val", tab.canvas.mapFromScene(item.mapToScene(item.slot_rect("val"))).boundingRect())
    ed = tab.canvas._editor[0]
    ed.setText("42")
    ed.returnPressed.emit()
    assert tab.canvas.ws.scripts[0].blocks[1].params["val"] == "42" and "LDI   R1, 42" in tab.code.toPlainText()


def test_window_load_and_run_from_blocks(qapp, seq_bridge, no_dialogs):
    import axil_client
    import look
    import seq_ui
    from tests.test_cmd_seq_studio import _session, _wait
    from tests.test_interfaces import _dispose, _in_thread
    page = seq_bridge
    c = _in_thread(qapp, lambda: axil_client.AxilClient(page.service.port, _session(page)))
    look.use_language("en")
    w = seq_ui.SeqWindow(c)
    _wait(qapp, w)
    assert w.tabs.currentWidget() is w.blocks
    assert [i.name for i in w.blocks.pmap.instances] == ["UART0", "ADC"]
    ws = B.Workspace([B.Script(0, 0, [
        B.Block("start"), B.Block("set", {"reg": "R1", "val": "0"}),
        B.Block("repeat", {"n": "5"}, [B.Block("alu", {"reg": "R1", "op": "ADD", "val": "1"})]),
        B.Block("std", {"d": "3", "val": "R1"}),
        B.Block("p_read", {"addr": "UART0.SETUP", "reg": "R2"}),
        B.Block("end")])])
    w.blocks.set_workspace(ws)
    assert w.blocks.asm_ok
    w.blocks.to_program.emit(True)               # Load and run
    _wait(qapp, w)
    w.auto.setChecked(False)
    w.refresh()
    _wait(qapp, w)
    assert w.editor.toPlainText() == w.blocks.prog.text and w.prog is not None
    assert w.last["status"].state == "DONE" and w.last["regs"][1] == 5
    assert page.link.m.dmem[0][3] == 5
    # stepping shows the block of the PC
    w.pulse(seq_ui.S.RESET)
    _wait(qapp, w)
    for _ in range(3):
        w.pulse(seq_ui.S.STEP)
        _wait(qapp, w)
    w.auto.setChecked(False)
    w.refresh()
    _wait(qapp, w)
    assert w.last["status"].state == "PAUSED" and w.blocks.canvas.active is not None
    w.blocks.modified = False                    # else closing asks about the unsaved block program
    _dispose(qapp, w, c)


def test_tab_data_types_ip_list_and_conversion(qapp, tab, monkeypatch):
    import blocks_ui
    # the type menu of a field value: the register map's type first, then every type
    f = B.Block("p_setf", {"field": "DEV.CTRL.DIV", "fval": "0x0010"})
    menu = tab.type_menu(f, "fval", tab)
    acts = [a for a in menu.actions() if a.data() is not None]
    assert acts[0].data() == "" and acts[0].isChecked() and "hex" in acts[0].text()
    assert "bin" in [a.data() for a in acts] and "enum" not in [a.data() for a in acts]
    B.set_type(f, "fval", "bin", tab.pmap)
    assert f.params["fval"] == "0b0000_0000_0001_0000" and B.type_label(f, "fval", tab.pmap) == "bin"
    assert "enum" in [a.data() for a in tab.type_menu(B.Block("p_setf", {"field": "DEV.CTRL.MODE"}), "fval", tab).actions()]
    # the IP picker lists the IPs with registers; choosing one shows its blocks
    ips = [tab.ip_box.itemData(i) for i in range(tab.ip_box.count())]
    assert ips == ["DEV"]                                                    # ADC has no registers
    tab.set_map(ENTRIES + [dict(ENTRIES[1], name="DEV2", base=0x00040000)], "SEQ")
    tab.ip_box.setCurrentIndex(tab.ip_box.findData("DEV2"))
    tab.ip_box.activated.emit(tab.ip_box.currentIndex())
    assert tab.inst == "DEV2"
    assert {i.block.params.get("addr") for i in tab.palette.items_ if i.block.kind == "p_write"} == {"DEV2.CTRL", "DEV2.DATA"}
    # one kind of block (its count on the tab), a search
    tab.set_mode("read")
    proj = [i.block for i in tab.palette.items_]
    assert {b.kind for b in proj} == {"p_read", "p_readd", "p_getf"}
    assert tab.mode_btns["read"].text().endswith(str(len(proj))) and tab.proj_box.isVisibleTo(tab)
    tab.set_mode("all")
    # another category: only its blocks, no IP picker
    tab.show_category("control")
    assert not tab.proj_box.isVisibleTo(tab) and {i.block.spec.cat for i in tab.palette.items_} == {"control"}
    tab.show_category("project")
    tab.search.setText("mode")
    tab.refill()
    kinds = {i.block.kind for i in tab.palette.items_}
    assert kinds and all(k.startswith("p_") for k in kinds)
    assert all("MODE" in blocks_ui.block_words(i.block).upper() for i in tab.palette.items_)
    tab.search.setText("forever")
    tab.refill()
    assert [i.block.kind for i in tab.palette.items_] == ["forever"]
    tab.search.setText("")
    tab.refill()
    # a group folds in and out
    n = len(tab.palette.items_)
    tab.palette.fold(tab.palette.groups[0][1])
    assert len(tab.palette.items_) < n
    tab.palette.fold(tab.palette.groups[0][1])
    assert len(tab.palette.items_) == n
    # an assembler program into blocks
    monkeypatch.setattr(tab, "confirm_discard", lambda: True)
    warned = []
    monkeypatch.setattr(blocks_ui.QMessageBox, "warning", lambda *a: warned.append(a[2]))
    src = "start:\n    LDI R1, 3\nl:  ADD R2, R1\n    LOOP R1, l\n    END\n"
    res = tab.convert_text(src)
    assert res and res.identical and tab.modified and not tab.path
    assert tab.asm_ok and "identical" not in tab.status.text() and "same instructions" in tab.status.text()
    assert not warned and tab.convert_text("    BOGUS R1\n") is False and "BOGUS" in warned[0]


def test_asm_to_blocks_round_trip():
    import asm2blocks as C
    ex = os.path.join(ROOT, "hdl", "cmd_seq", "sw", "examples")
    files = [os.path.join(ex, f) for f in sorted(os.listdir(ex)) if f.endswith(".s")]
    assert files
    for path in files:
        with open(path, encoding="utf-8") as fh:
            res = C.convert(fh.read(), PMAP, SYMS, 9, 8, ex)
        assert res.identical, path
    # a generated program comes back as the same blocks, project blocks included
    ws = program(blk("p_setf", field="DEV.CTRL.MODE", fval="fast"),
                 blk("p_waitf", field="DEV.STAT.READY", op="eq", fval="1"),
                 blk("repeat", n="4", body=[blk("p_write", addr="DEV.DATA", val="R1")]),
                 blk("end"))
    text = B.generate(ws, PMAP, SYMS).text
    res = C.convert(text, PMAP, SYMS, 9, 8, ".")
    assert res.identical and res.raw == 0
    kinds = [b.kind for b in res.ws.scripts[0].blocks]
    assert kinds == ["start", "p_setf", "p_waitf", "repeat", "end"]
    with pytest.raises(C.ConvertError):
        C.convert("    BOGUS\n", PMAP, SYMS, 9, 8, ".")


def test_typed_values():
    import valfmt as V
    w = blk("p_write", addr="DEV.CTRL", val="0b1010")
    assert B.literal_value(w, "val", PMAP) == (10, None)
    B.set_type(w, "val", "udec", PMAP)
    assert w.params["val"] == "10" and w.params["val:fmt"] == "udec"
    B.set_type(w, "val", None, PMAP)
    assert w.params["val"] == "0x0000000A" and "val:fmt" not in w.params
    f = blk("p_setf", field="DEV.CTRL.MODE", fval="fast")
    assert B.literal_value(f, "fval", PMAP)[0] == 5
    big = blk("p_setf", field="DEV.CTRL.MODE", fval="9")
    assert isinstance(B.literal_value(big, "fval", PMAP)[1], V.FmtError)
    p = B.generate(program(big, blk("end")), PMAP, SYMS)
    assert p.errors and "does not fit" in p.messages()[0][1]
    assert V.format_value(0xA5, 8, "bin") == "0b1010_0101" and V.parse_value("-1", 8, "sdec") == 0xFF
    assert V.format_value(0x0180, 16, "sfix8") == "1.5" and V.parse_value("1.5", 16, "ufix8") == 0x180


def test_tab_copy_paste_and_disable(qapp, tab):
    """Ctrl+C / Ctrl+V of the selection, duplicate, cut, disable and copy as assembly."""
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QKeyEvent
    from PySide6.QtWidgets import QApplication
    c = tab.canvas
    main = c.ws.scripts[0].blocks
    first = main[1]                                         # set R1 to 0

    def key(k, mod=Qt.KeyboardModifier.ControlModifier):
        c.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, k, mod))
    c.select(first.id)
    key(Qt.Key.Key_C)
    assert c.clipboard_blocks()[0].kind == "set"
    assert "set R1 to 0" in QApplication.clipboard().text()
    key(Qt.Key.Key_V)                                       # pasted under the selected block
    assert [b.kind for b in main[:3]] == ["start", "set", "set"] and c.sel == {main[2].id}
    key(Qt.Key.Key_D)                                       # duplicate
    assert [b.kind for b in main[:4]] == ["start", "set", "set", "set"]
    n = len(tab.history)
    key(Qt.Key.Key_X)                                       # cut
    assert [b.kind for b in main[:4]] == ["start", "set", "set", "repeat"] and len(tab.history) == n + 1
    # several blocks: Ctrl+click, then copy and paste as a new stack
    c.select(main[1].id)
    c.select(main[3].id, add=True)
    assert len(c.top_selection()) == 2
    c.copy()
    c.select(None)
    c.paste(at=c.mapToScene(0, 0))
    assert len(c.ws.scripts) == 2 and [b.kind for b in c.ws.scripts[1].blocks] == ["set", "repeat"]
    # disable: left out of the program; enable again
    c.select(main[1].id)
    key(Qt.Key.Key_Slash)
    assert B.is_off(main[1]) and "(disabled)" in tab.code.toPlainText()
    key(Qt.Key.Key_Slash)
    assert not B.is_off(main[1])
    # the selected blocks as assembler lines
    c.select(main[1].id)
    c.copy_assembly()
    assert "LDI   R1, 0" in QApplication.clipboard().text()
    # select all and delete
    key(Qt.Key.Key_A)
    assert c.sel == {b.id for b in c.ws.blocks()}
    key(Qt.Key.Key_Delete, Qt.KeyboardModifier.NoModifier)
    assert not c.ws.scripts
    tab.undo()
    assert c.ws.scripts


def test_tab_write_fields_block_inputs(qapp, tab):
    """'write fields of' on the canvas: one row per field, menus for bool / meaning, keep."""
    from PySide6.QtCore import QPointF
    c = tab.canvas
    b = next(i.block for i in tab.palette.items_ if i.block.kind == "p_writef").copy()
    c.drop_stack([b], QPointF(0, 0), 40)
    c.render()
    it = c.items_[b.id]
    assert len(it.geo.rows) == 4 and it.slot_rect("f:MODE") is not None
    menu = tab.slot_menu(b, "f:EN", tab)
    data = [a.data() for a in menu.actions() if isinstance(a.data(), str)]
    assert data[:2] == ["true", "false"] and "keep" in data and "__text__" in data
    assert [a.data() for a in tab.slot_menu(b, "f:MODE", tab).actions()][:2] == ["off", "fast"]
    c.set_param(b, "f:EN", "true")
    assert b.params["f:EN"] == "true"
    # another register: the field inputs follow it
    c.set_param(b, "addr", "DEV.CTRL")
    assert b.params["f:EN"] == "false"
    menu = tab.slot_menu(b, "addr", tab)
    assert [a.data() for a in menu.actions() if a.data()] == ["DEV.CTRL"]       # DATA has no fields
