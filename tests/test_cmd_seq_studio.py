"""cmd_seq in AXIL Studio: the command sequencer subsystem type, its register map in the address
map, the generated outputs, the assembler symbols and the cmd_seq interface window."""

import filecmp
import os
import sys
import time

import pytest

from axil_studio.core import addrmap as A
from axil_studio.core import cheader, cmdseq
from axil_studio.core.library import IPLibrary
from axil_studio.core.model import IPInstance, Project
from tests.cmdseq_fake import FakeSeqLink
from tests.test_interfaces import _dispose, _in_thread, _pump_until

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EX = os.path.join(ROOT, "examples", "cmd_seq")
DEMO = os.path.join(EX, "cmd_seq_demo.axproj.json")
IFACE = os.path.join(ROOT, "interfaces", "cmd_seq")
sys.path.insert(0, IFACE)
sys.path.insert(1, os.path.join(ROOT, "interfaces", "sdk"))
import axil_client  # noqa: E402


# ---------------------------------------------------------------- model and address map
def test_subsystem_type_round_trip_and_rules():
    p = Project.load(DEMO)
    seq = p.get_instance("SEQ0")
    assert seq.sequencer and seq.self_window == cmdseq.OWN_WINDOW and not A.validate(p)
    seq.seq = {"IMEM_AW": 10, "PT_TIMEOUT": 64}
    again = Project.from_data(p.to_data()).get_instance("SEQ0")
    assert again.sequencer and again.seq == {"IMEM_AW": 10, "PT_TIMEOUT": 64}
    assert cmdseq.settings(again)["IMEM_AW"] == 10 and cmdseq.settings(again)["DMEM_AW"] == 8
    plain = A.add_bridge(p, name="GRP")                   # not every subsystem is a sequencer
    plain.children.append(IPInstance("E1", "", 0, 0, False, 0x10))
    A.readdress(p)
    assert not plain.sequencer and not A.validate(p)
    # rules: 64 KB own window, 64 KB-aligned base, parameter ranges
    seq.self_window = 0x1000
    assert any("64 KB" in e for e in A.validate(p))
    seq.self_window = cmdseq.OWN_WINDOW
    seq.seq = {"DMEM_AW": 14}
    assert any("DMEM_AW" in e for e in A.validate(p))
    seq.seq = None
    seq.base = 0x03008000
    assert any("64 KB boundary" in e for e in A.validate(p))


def test_cmd_seq_is_not_a_plain_slave():
    p = Project.load(DEMO)
    p.ips.append(cmdseq.register_map())
    p.instances.append(IPInstance("BAD", "cmd_seq"))
    A.readdress(p)
    assert any("subsystem type" in e for e in A.validate(p))


def test_own_registers_in_address_ips_and_headers():
    p = Project.load(DEMO)
    ips = {i.name: i for i in p.address_ips()}
    assert ips["SEQ0"].base == 0x03000000 and ips["SEQ0"].panel == "cmd_seq"
    assert ips["SEQ0"].get_register("STATUS").offset == 0x0C and ips["UART0"].base == 0x03010000
    h = cheader.gen_system_header(p)
    assert "#define CMD_SEQ_CTRL_OFFSET  0x08u" in h and "#define SEQ0_CTRL  (SEQ0_BASE + CMD_SEQ_CTRL_OFFSET)" in h
    inc = cheader.gen_asm_include(p)
    assert ".equ SEQ0_CTRL  0x03000008" in inc and ".equ UART0_PHY_CTRL  0x03010010" in inc
    assert ".equ SEQ0_CTRL_RUN_MASK   0x00000001" in inc


def test_library_matches_the_register_map():
    lib = IPLibrary.load(os.path.join(EX, "cmd_seq.axlib.json"))
    ip = lib.get("cmd_seq").ip
    ref = cmdseq.register_map()
    assert [r.to_dict() for r in ip.registers] == [r.to_dict() for r in ref.registers]
    assert ip.panel == "cmd_seq" and ip.version == cmdseq.VERSION


def test_instance_template():
    p = Project.load(DEMO)
    seq = p.get_instance("SEQ0")
    seq.seq = {"DMEM_AW": 6}
    t = cmdseq.instance_template(seq, p)
    assert ".SELF_ID     (8'h00)" in t and ".DMEM_AW     (6)" in t and "MASTER0 of axil_xbar_SEQ0" in t
    assert t.count(".S_AXI_") == 21 and t.count(".M_AXI_") == 19


def test_seqasm_copy_is_the_same():
    assert filecmp.cmp(os.path.join(ROOT, "hdl", "cmd_seq", "sw", "seqasm.py"),
                       os.path.join(IFACE, "seqasm.py"), shallow=False)


def test_symbols_and_include(tmp_path):
    import seq_core as S
    import seqasm
    p = Project.load(DEMO)
    inc = tmp_path / "demo_map.inc"
    inc.write_text(cheader.gen_asm_include(p))
    src = 'LDI R1, 0xC6\nWR [UART0_PHY_CTRL], R1\nRD R2, [ADC_BASE+4]\nEND\n'
    a, _ = seqasm.assemble('.include "demo_map.inc"\n' + src, base_dir=str(tmp_path))
    # the interface gets the same names from the service's address map
    entries = [{"name": i.name, "base": i.base,
                "registers": [r.to_dict() for r in (p.definition_of(i).registers if p.definition_of(i) else [])]}
               for i, _ in p.walk()]
    b, _, lines = S.assemble(src, 9, 8, S.symbols(entries))
    assert [w for _, w, _ in a] == [w for _, w, _ in b] and lines == {0: 1, 1: 2, 2: 3, 3: 4}


# ---------------------------------------------------------------- service and window
@pytest.fixture
def seq_bridge(qapp):
    from axil_studio.interfaces.host import InterfaceService
    from axil_studio.project import ProjectContext
    from axil_studio.tools.debug_bridge import DebugBridgePage
    ctx = ProjectContext(qapp)
    ctx.project = Project.load(DEMO)
    page = DebugBridgePage(ctx)
    page.link.close()
    page.link = FakeSeqLink(0x03000000)
    page._update_controls()
    page.service = InterfaceService(page)
    page.service._listen()
    yield page
    page.shutdown()


def _session(page, ip="SEQ0"):
    import secrets
    from axil_studio.interfaces.host import Session
    tok = secrets.token_hex(8)
    page.service.sessions[tok] = Session(tok, page.ifaces["cmd_seq"], "project", ip)
    return tok


def test_service_address_map(qapp, seq_bridge):
    page = seq_bridge
    assert "cmd_seq" in page.ifaces
    c = _in_thread(qapp, lambda: axil_client.AxilClient(page.service.port, _session(page)))
    assert c.ip["name"] == "SEQ0" and c.ip["panel"] == "cmd_seq"
    m = _in_thread(qapp, c.address_map)
    kinds = {e["name"]: (e["kind"], e["parent"]) for e in m}
    assert kinds["SEQ0"] == ("cmd_seq", "") and kinds["UART0"] == ("ip", "SEQ0") and kinds["ADC"] == ("external", "SEQ0")
    assert _in_thread(qapp, lambda: c.read(0x00)) == 0x5EC00200
    c.close()


def _wait(qapp, w):
    assert _pump_until(qapp, lambda: w.bus.pending == 0, 10)


def test_window_assemble_load_run_step(qapp, seq_bridge, no_dialogs):
    import look
    import seq_ui
    page = seq_bridge
    c = _in_thread(qapp, lambda: axil_client.AxilClient(page.service.port, _session(page)))
    look.use_language("en")
    w = seq_ui.SeqWindow(c)
    _wait(qapp, w)
    assert w.imem_aw == 9 and w.dmem_aw == 8 and w.dmem.rowCount() == 256 and len(w.syms) > 50
    w.editor.setPlainText("        LDI R1, 0\nloop:   ADD R1, 1\n        STD D[3], R1\n"
                          "        CMP R1, 5\n        BR LO, loop\n        RD R2, [UART0_PHY_CTRL]\n        END\n")
    assert w.assemble() and len(w.prog) == 7
    # load: STOP / RESET, the words, then IMEM_CNT / IMEM_SUM are checked
    w.load()
    _wait(qapp, w)
    link = page.link
    assert link.cnt == 7 and link.m.imem[6] == w.prog[6][1]
    assert w.card_pill.text() == "Device code ✓ up to date"
    assert page.service.lock_owner is None                  # the lock is given back
    # run to the end
    w.auto.setChecked(False)
    w.pulse(seq_ui.S.RUN)
    w.auto.setChecked(False)
    _wait(qapp, w)
    w.refresh()
    _wait(qapp, w)
    assert w.last["status"].state == "DONE" and w.last["regs"][1] == 5
    assert w.st_vals["state"].text() == "Done"
    w.tabs.setCurrentWidget(w.dmem_page)
    _wait(qapp, w)
    assert w.dmem.item(3, 2).text() == "0x00000005"
    # step and run to a line
    w.pulse(seq_ui.S.RESET)
    _wait(qapp, w)
    w.pulse(seq_ui.S.STEP)
    _wait(qapp, w)
    assert w.last["status"].state == "PAUSED" and w.last["status"].pc == 1
    cur = w.editor.textCursor()
    cur.setPosition(w.editor.document().findBlockByNumber(5).position())
    w.editor.setTextCursor(cur)
    w.run_to_line()
    _wait(qapp, w)
    w.refresh()
    _wait(qapp, w)
    assert w.last["status"].pc == 5 and w.last["regs"][1] == 5 and w.st_vals["line"].text().startswith("6:")
    # an assembler error points at its line
    w.editor.setPlainText("LDI R1, 1\nFOO R2\n")
    assert not w.assemble() and w._err_line == 2
    _dispose(qapp, w, c)


def test_window_reports_a_bad_load(qapp, seq_bridge, no_dialogs, monkeypatch):
    import look
    import seq_ui
    page = seq_bridge
    c = _in_thread(qapp, lambda: axil_client.AxilClient(page.service.port, _session(page)))
    look.use_language("en")
    w = seq_ui.SeqWindow(c)
    _wait(qapp, w)
    w.editor.setPlainText("NOP\nEND\n")
    assert w.assemble()
    orig = page.link.write

    def lossy(addr, value):                      # the first instruction word is lost
        if addr == 0x03000024 and value == 0 and page.link.sum == 0 and page.link.phase == 0:
            return orig(addr, 0x5)
        return orig(addr, value)
    monkeypatch.setattr(page.link, "write", lossy)
    w.load()
    _wait(qapp, w)
    assert w.msg.text() == "Load failed" and w.card_pill.text() == "Device code differs from this code"
    _dispose(qapp, w, c)


def test_interface_texts_are_translated():
    import json
    import re
    src = ""
    for name in ("seq_ui.py", "blocks_ui.py", "asm_editor.py"):
        with open(os.path.join(IFACE, name), encoding="utf-8") as fh:
            src += fh.read()
    keys = set(re.findall(r'tr\("((?:[^"\\]|\\.)*)"\)', src))
    keys = {k.encode().decode("unicode_escape").encode("latin-1").decode("utf-8") for k in keys}
    keys |= {"Command sequencer", "Idle", "Running", "Paused", "Done", "Error", "Cancel"}
    # the window's tables of feeds, read error policies, control bits and register columns
    import seq_ui
    keys |= {t for _, n, h, _ in seq_ui.FEEDS for t in (n, h)} | {t for _, t in seq_ui.POLICIES}
    keys |= {d for _, _, d in seq_ui.CONTROL_BITS} | set(seq_ui.REG_COLUMNS)
    keys |= {t for _, t in seq_ui.VIEWS}
    # the block editor: block texts, tips, categories, menus and the messages of the generator
    import blocks
    import blocks_ui
    for spec in blocks.SPECS.values():
        keys |= {r for r in spec.rows if r} | ({spec.tip} if spec.tip else set())
    keys |= {t for _, t, _ in blocks.CATEGORIES} | {lbl for lbl, _ in blocks.CMP_OPS} | {t for _, t in blocks.MODE_TITLES}
    keys |= {"add", "subtract", "and", "or", "xor", "shift left", "shift right", blocks_ui.FILTER,
             blocks_ui.OPEN_FILTER}
    # data types and the messages of their values; branch flags
    import valfmt
    keys |= {lbl for _, lbl in valfmt.FORMATS} | {lbl for lbl, _ in blocks.FLAGS}
    with open(os.path.join(IFACE, "valfmt.py"), encoding="utf-8") as fh:
        keys |= set(re.findall(r'FmtError\("((?:[^"\\]|\\.)*)"', fh.read()))
    with open(os.path.join(IFACE, "blocks.py"), encoding="utf-8") as fh:
        gen = fh.read()
    keys |= set(re.findall(r'self\.err\(b, "((?:[^"\\]|\\.)*)"', gen))
    keys |= set(re.findall(r'errors\.append\(\([^,]+, "((?:[^"\\]|\\.)*)"', gen))
    with open(os.path.join(IFACE, "texts_tr.json"), encoding="utf-8") as fh:
        tr_ = json.load(fh)
    assert sorted(keys - set(tr_)) == []


def test_debug_bridge_tree_opens_the_sequencer(qapp, seq_bridge, monkeypatch):
    """The sequencer subsystem is a selectable IP row (its own registers, the interface button,
    double-click), with its slaves under it."""
    from axil_studio.tools.debug_bridge import ROLE
    page = seq_bridge
    page._fill_tree()
    it = page._find_item(("project", "SEQ0", None))
    assert it is not None and it.data(0, ROLE) == ("project", "SEQ0", None)
    kids = {it.child(i).text(0) for i in range(it.childCount())}
    assert "UART0" in kids and "CTRL" not in kids           # blocks only; registers are listed beside
    page.select_key(("project", "SEQ0", "CTRL"))            # a register of it
    regs = {page.regs.topLevelItem(i).text(0) for i in range(page.regs.topLevelItemCount())}
    assert {"CTRL", "STATUS"} <= regs and "UART0" not in regs
    assert page.panel_btn.isVisibleTo(page) and page.ip.name == "SEQ0" and page.reg.name == "CTRL"
    opened = []
    monkeypatch.setattr(page, "open_panel", lambda g=None, n=None: opened.append((g, n)))
    page._tree_double_click(it)
    assert opened == [("project", "SEQ0")]


def test_edited_program_loads_again(qapp, seq_bridge, no_dialogs):
    """Change the program text and load again: the new words reach I-mem, and the Debug Bridge
    shows every IMEM_DATA write with its value (a data port: never "no change")."""
    import look
    import seq_ui
    page = seq_bridge
    c = _in_thread(qapp, lambda: axil_client.AxilClient(page.service.port, _session(page)))
    look.use_language("en")
    w = seq_ui.SeqWindow(c)
    _wait(qapp, w)
    w.editor.setPlainText("        LDI R1, 1\n        END\n")
    w.load()
    _wait(qapp, w)
    first = page.link.m.imem[0]
    cur = w.editor.textCursor()
    cur.setPosition(w.editor.document().findBlockByNumber(0).position() + len("        LDI R1, 1"))
    w.editor.setTextCursor(cur)
    cur.insertText("7")                                   # LDI R1, 17
    assert w.prog is None                                 # edited: assembled again on load
    w.load()
    _wait(qapp, w)
    assert page.link.m.imem[0] != first and page.link.m.imem[0] == w.prog[0][1]
    assert w.card_pill.text() == "Device code ✓ up to date"
    ip, reg = page._resolve(("project", "SEQ0", "IMEM_DATA"))
    a = ip.address(reg)
    page.last_written[a] = 0x11111111
    assert page._write_text(reg, a, 0x22222222) == "IMEM_DATA ← 0x22222222"
    assert page._write_text(reg, a, 0x11111111) == "IMEM_DATA ← 0x11111111"
    w.editor.document().setModified(False)
    _dispose(qapp, w, c)


def test_read_errors_do_not_stop_live_updates(qapp, seq_bridge, no_dialogs):
    """A failed periodic read: no dialog, live updates stay on, the feed is retried more slowly
    and a banner says so; a good read hides it. "Pause that feed" pauses only that feed."""
    import look
    import seq_ui
    from tests.test_interfaces import _pump_until
    page = seq_bridge
    c = _in_thread(qapp, lambda: axil_client.AxilClient(page.service.port, _session(page)))
    look.use_language("en")
    w = seq_ui.SeqWindow(c)
    _wait(qapp, w)
    orig = page.link.read

    def bad(addr):
        raise TimeoutError(f"Read timeout at 0x{addr:08X}")
    page.link.read = bad
    w.tabs.setCurrentWidget(w.run_page)
    w.auto.setChecked(True)
    assert _pump_until(qapp, lambda: w.read_errors >= 1, 5)
    st = w.feeds["status"]
    assert w.auto.isChecked() and not no_dialogs and st.failures >= 1 and not st.paused
    assert w.banner.isVisibleTo(w) and "Retrying every" in w.banner.text.text()
    assert st.due - seq_ui.time.monotonic() > 0.5                # slowed down (at least 1 s)
    assert "retrying" in w.live_btn.text()
    page.link.read = orig
    w.retry_now()
    _wait(qapp, w)
    assert st.failures == 0 and not w.banner.isVisibleTo(w) and "read errors" in w.read_lbl.text()
    # pause that feed
    w.set_policy("pause")
    page.link.read = bad
    st.due = 0
    assert _pump_until(qapp, lambda: st.paused, 5)
    assert w.auto.isChecked() and w.banner.resume.isVisibleTo(w)
    page.link.read = orig
    w.resume_feeds()
    assert not st.paused and not w.banner.isVisibleTo(w)
    # a feed switched off is not read
    w.set_feed("status", enabled=False)
    w.set_feed("imem", enabled=False)
    w.auto.setChecked(False)
    _wait(qapp, w)
    assert c.settings["live"]["feeds"]["status"]["on"] is False and c.settings["live"]["policy"] == "pause"
    # the old way: stop and show a dialog
    w.set_policy("dialog")
    w.set_feed("status", enabled=True)
    page.link.read = bad
    w.auto.setChecked(True)
    assert _pump_until(qapp, lambda: no_dialogs, 5)
    assert not w.auto.isChecked() and no_dialogs[0][0] == "critical"
    page.link.read = orig
    _wait(qapp, w)
    _dispose(qapp, w, c)


def test_dmem_clear_columns_and_symbols(qapp, seq_bridge, no_dialogs):
    import look
    import seq_ui
    page = seq_bridge
    c = _in_thread(qapp, lambda: axil_client.AxilClient(page.service.port, _session(page)))
    look.use_language("en")
    w = seq_ui.SeqWindow(c)
    _wait(qapp, w)
    m = page.link.m
    for i in range(256):
        m.dmem[0][i] = i + 1
    # clear a range, then everything
    w.clear_dmem(10, 5, 0)
    _wait(qapp, w)
    assert [m.dmem[0][i] for i in range(9, 16)] == [10, 0, 0, 0, 0, 0, 16]
    w.clear_dmem(0, 256, 0xAA)
    _wait(qapp, w)
    assert set(m.dmem[0]) == {0xAA}
    # the table: non-zero filter and search
    w.tabs.setCurrentWidget(w.dmem_page)
    _wait(qapp, w)
    w.dmem_nz.setChecked(True)
    assert not w.dmem.isRowHidden(3)
    w.dmem_find.setText("7")
    assert not w.dmem.isRowHidden(7) and w.dmem.isRowHidden(8)
    # cleared when a program is loaded (option of the clear dialog)
    w.dmem_opts = {"on_load": True, "value": 0}
    w.editor.setPlainText("NOP\nEND\n")
    w.load()
    _wait(qapp, w)
    assert set(m.dmem[0]) == {0} and w.card_pill.text() == "Device code ✓ up to date"
    # register columns can be hidden and are remembered
    act = next(a for a in w.col_menu.actions() if a.data() == "Binary")
    act.setChecked(False)
    assert w.regs.isColumnHidden(4) and not w.regs.isColumnHidden(1)
    assert c.settings["reg_columns"] == ["Hex", "Unsigned", "Signed"]
    w.refresh()
    _wait(qapp, w)
    assert w.regs.item(0, 3).text() == "0"
    # symbols: the program's labels and the address map; a problem with its line
    w.editor.setPlainText("start:  LDI R1, 1\n        WR [UART0_PHY_CTRL], R1\n        END\n")
    assert w.assemble()
    names = [w.sym_table.item(i, 0).text() for i in range(w.sym_table.rowCount())]
    assert names[0] == "start" and "UART0_PHY_CTRL" in names
    w.sym_filter.setText("phy_ctrl")
    shown = [w.sym_table.item(i, 0).text() for i in range(w.sym_table.rowCount()) if not w.sym_table.isRowHidden(i)]
    assert shown and all("PHY_CTRL" in n for n in shown)
    w.editor.setPlainText("LDI R1, 1\nBOGUS\n")
    assert not w.assemble()
    assert w.problems.count() == 1 and w.problems_box.isVisibleTo(w.program_page) and w.editor.err_line == 2
    assert w.problems_title.text().endswith("1")
    w.editor.setPlainText("LDI R1, 1\n")
    assert w.assemble() and not w.problems_box.isVisibleTo(w.program_page)
    w.editor.setPlainText("LDI R1, 1\nBOGUS\n")
    assert not w.assemble()
    # find and comment
    w.find_bar.edit.setText("BOGUS")
    assert w.editor.textCursor().selectedText() == "BOGUS"
    w.editor.goto_line(1)
    w.toggle_comment()
    assert w.editor.toPlainText().startswith("; LDI")
    w.toggle_comment()
    assert w.editor.toPlainText().startswith("LDI")
    w.editor.document().setModified(False)
    _dispose(qapp, w, c)
