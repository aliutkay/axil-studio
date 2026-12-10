"""Debug Bridge layout: blocks beside their registers, search over blocks / registers / fields /
addresses, the board's state on the connection bar and the traffic with source, direction and
target block."""

import os
import sys
import time

import pytest

from axil_studio.core import hexbus
from axil_studio.core.model import Project
from tests.test_interfaces import _in_thread, _pump_until, _session

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EX = os.path.join(ROOT, "ips", "axiluart_phy", "examples")
sys.path.insert(0, os.path.join(ROOT, "interfaces", "sdk"))
import axil_client  # noqa: E402

U1 = 0x60002000


@pytest.fixture
def sim_page(qapp, no_dialogs):
    """The Debug Bridge on the simulated board (hexbus simulator) with the uart_phy demo."""
    from axil_studio.interfaces.host import InterfaceService
    from axil_studio.project import ProjectContext
    from axil_studio.tools.debug_bridge import DebugBridgePage
    ctx = ProjectContext(qapp)
    ctx.project = Project.load(os.path.join(EX, "uart_phy_demo.axproj.json"))
    page = DebugBridgePage(ctx)
    page.link.open(hexbus.SIM_PORT, 115200)
    page.port_cb.setCurrentText(hexbus.SIM_PORT)
    page._update_controls()
    page.service = InterfaceService(page)
    page.service._listen()
    yield page
    page.shutdown()


def _regs(page):
    return [page.regs.topLevelItem(i).text(0) for i in range(page.regs.topLevelItemCount())]


def _wait_bus(qapp, page, t=5):
    return _pump_until(qapp, lambda: page.bus.pending == 0, t)


def _rows(page):
    page._flush_traffic()
    t = page.traffic
    return [[t.topLevelItem(i).text(c) for c in range(9)] for i in range(t.topLevelItemCount())]


def test_blocks_beside_their_registers(qapp, sim_page):
    page = sim_page
    # the tree holds blocks only, with their base and register count
    uart0 = page._find_item(("project", "UART0", None))
    assert uart0 is not None and uart0.childCount() == 0
    assert uart0.text(1) == "0x60001000" and int(uart0.text(2)) == len(page.ctx.address_ips()[0].registers)
    assert "2 blocks" in page.blocks_info.text()
    page.tree.setCurrentItem(uart0)
    assert "SETUP" in _regs(page) and page.block_title.text() == "UART0"
    assert "0x60001000–0x60001FFF" in page.block_sub.text()
    assert page.reg is None                                         # a block: no register yet
    # a register: the panel; filter by a field name
    page.select_key(("project", "UART0", "SETUP"))
    assert page.reg.name == "SETUP" and page.ip.name == "UART0"
    page.reg_filter.setText("zzz_nothing")
    assert all(page.regs.topLevelItem(i).isHidden() for i in range(page.regs.topLevelItemCount()))
    page.reg_filter.clear()
    # read all: the value column fills in
    page.read_all()
    assert _wait_bus(qapp, page)
    _pump_until(qapp, lambda: False, 0.2)
    it = page._reg_item(("project", "UART0", "SETUP"))
    assert it.text(4).startswith("0x")
    # raw address access is in the menu, not in the tree
    page.open_raw(0x60002010)
    assert page.group == "raw" and page.raw.base == 0x60002010 and _regs(page) == ["Raw address"]
    assert page.block_title.text() == "Raw address access"


def test_search_blocks_registers_fields_addresses(qapp, sim_page):
    page = sim_page
    res = page.search("setup")
    assert res[0][0] == "reg" and res[0][1] == "SETUP"
    # a bit field: its register is the target, the field name rides along
    reg = page.ctx.address_ips()[0].registers[0]
    f = reg.fields[0]
    hits = [r for r in page.search(f.name) if r[0] == "field"]
    assert hits and hits[0][2][2] is not None and hits[0][6] == f.name
    # an address: the register there, and raw access
    res = page.search("0x60002000")
    assert res[0][0] == "addr" and res[0][2][1] == "UART1" and res[-1][0] == "raw"
    assert page.search("0x7FFF0000")[0][0] == "raw"
    # typing shows the results instead of the tree; Enter opens the first one
    page.search_ed.setText("setup")
    assert page.results.isVisibleTo(page) and not page.tree.isVisibleTo(page)
    page._search_enter()
    assert page.reg is not None and page.reg.name == "SETUP"
    page.search_ed.clear()
    assert page.tree.isVisibleTo(page) and not page.results.isVisibleTo(page)


def test_traffic_shows_source_direction_and_target(qapp, sim_page):
    page = sim_page
    page.clear_traffic()
    page.select_key(("project", "UART1", "SETUP"))
    page.value_ed.setText("0x400001B2")
    page.write_reg()
    assert _wait_bus(qapp, page)
    rows = _rows(page)
    w = next(r for r in rows if r[2].startswith("WR"))
    assert w[1] == "Register panel" and w[3] == "UART1" and w[4] == f"0x{U1:08X}"
    assert w[5].startswith("SETUP") and w[6] == "0x400001B2" and w[8] == "✓"
    assert any(r[2].startswith("RD") and r[1] == "Register panel" for r in rows)   # the read-back
    # an IP interface: its name is the source
    c = _in_thread(qapp, lambda: axil_client.AxilClient(page.service.port, _session(page, "UART1")))
    _in_thread(qapp, lambda: c.write(0x10, 0x55))
    _pump_until(qapp, lambda: any("UART1" in r[1] and r[2].startswith("WR") for r in _rows(page)), 3)
    row = next(r for r in _rows(page) if "UART1" in r[1] and r[2].startswith("WR"))
    assert row[3] == "UART1" and row[4] == f"0x{U1 + 0x10:08X}" and row[6] == "0x00000055"
    # background reads stay out unless asked for
    n = len(_rows(page))
    _in_thread(qapp, lambda: c.read(0x10, quiet=True))
    assert len(_rows(page)) == n
    page.bg_chk.setChecked(True)
    _in_thread(qapp, lambda: c.read(0x10, quiet=True))
    _pump_until(qapp, lambda: len(_rows(page)) > n, 2)
    assert len(_rows(page)) > n
    # double-click a row: its register is shown
    page._traffic_goto(page.traffic.topLevelItem(page.traffic.topLevelItemCount() - 1))
    assert page.ip.name == "UART1"
    c.close()


def test_board_state_on_the_connection_bar(qapp, sim_page):
    page = sim_page
    # the simulator answers the bridge ping
    assert _pump_until(qapp, lambda: page._board == "ok", 3)
    assert "Board responding" in page.conn_pill.text() and "last answer" in page.conn_info.text()
    # a port that is open but silent: the ping times out
    class Silent:
        def write(self, data):
            return len(data)

        def read(self, n=1):
            time.sleep(0.01)
            return b""

        def close(self):
            pass
    page.link.timeout = 0.2
    page.link.attach(Silent())
    page._board = "closed"
    page._update_controls()
    assert page._board in ("checking", "silent")
    assert _pump_until(qapp, lambda: page._board == "silent", 3)
    assert "no answer from the board" in page.conn_pill.text()
    page.link.close()
    page._update_controls()
    assert page._board == "closed" and page.conn_info.text() == ""


def test_traffic_window_filters_and_detail(qapp, sim_page):
    page = sim_page
    page.clear_traffic()
    page.select_key(("project", "UART1", "SETUP"))
    page.value_ed.setText("0x400001B2")
    page.write_reg()
    assert _wait_bus(qapp, page)
    w = page.open_traffic()
    _pump_until(qapp, lambda: w.tree.topLevelItemCount() > 0, 2)
    texts = [w.tree.topLevelItem(i).text(4) for i in range(w.tree.topLevelItemCount())]
    assert "W" in texts and "R" in texts
    # only writes
    for k in ("R", "Rn", "SCAN", "LINK"):
        w.toggles[k].setChecked(False)
    rows = [w.tree.topLevelItem(i) for i in range(w.tree.topLevelItemCount())]
    assert rows and all(r.text(4) == "W" for r in rows)
    assert rows[-1].text(5) == "UART1" and rows[-1].text(6) == "0x6000_2000"
    # the detail of the write: the path to the register, bit fields, raw hexbus lines
    w.tree.setCurrentItem(rows[-1])
    nodes, links = w.path.nodes, w.path.links
    assert [n[0] for n in nodes][:4] == ["CLIENT", "HOST", "HOST", "BRIDGE"]
    assert nodes[-2][2] == "UART1" and nodes[-1][2] == "SETUP" and links[-1][:2] == ("AW+W", "BRESP OKAY")
    assert w.d_fields.topLevelItemCount() > 0 and "TX" in w.d_tx.text() and w.h_st.text() == "OK"
    # a block unticked in the sidebar hides its transactions
    from PySide6.QtCore import Qt
    it = next(w.blk_tree.topLevelItem(i) for i in range(w.blk_tree.topLevelItemCount())
              if w.blk_tree.topLevelItem(i).text(0) == "UART1")
    it.setCheckState(0, Qt.CheckState.Unchecked)
    assert w.tree.topLevelItemCount() == 0
    it.setCheckState(0, Qt.CheckState.Checked)
    # new transactions arrive while open; pause holds them
    w.pause_btn.setChecked(True)
    n = w.tree.topLevelItemCount()
    page.write_reg()
    assert _wait_bus(qapp, page)
    _pump_until(qapp, lambda: w._held > 0, 2)
    assert w.tree.topLevelItemCount() == n
    w.pause_btn.setChecked(False)
    assert w.tree.topLevelItemCount() > n
    w.close()


def test_connection_panel_and_link_clients(qapp, sim_page):
    page = sim_page
    assert _pump_until(qapp, lambda: page._board == "ok", 3)
    page.read_reg() if page.reg else None
    p = page.open_connection()
    assert "Board responding" in p.title.text()
    assert "RTT min / avg / max" in p.kv and "Bus errors" in p.kv and p.kv["Port"].text().startswith("SIMULATOR")
    p.hide()
    c = _in_thread(qapp, lambda: axil_client.AxilClient(page.service.port, _session(page, "UART1")))
    _in_thread(qapp, lambda: c.write(0x10, 0x55))
    w = page.open_clients()
    _pump_until(qapp, lambda: any("UART1" in w.tree.topLevelItem(i).text(0)
                                  for i in range(w.tree.topLevelItemCount())) or (w.refresh() and False), 3)
    names = [w.tree.topLevelItem(i).text(0) for i in range(w.tree.topLevelItemCount())]
    assert names[:2] == ["Register panel", "Live watch"] and any("UART1" in n for n in names)
    # a lock shows in the arbitration list
    lk = _in_thread(qapp, lambda: c.lock())
    _pump_until(qapp, lambda: bool(page.arbiter.locks), 2)
    w.refresh()
    assert w.locks.topLevelItem(0).text(1) == "exclusive" or w.locks.topLevelItem(0).text(1) == "link"
    _in_thread(qapp, lambda: c.unlock(lk))
    c.close()
    w.close()
    page.link.close()
    page._update_controls()
    p = page.open_connection()
    assert "Not connected" in p.title.text()
    p.hide()


def test_measured_timing_merge_and_idle(qapp, sim_page):
    page = sim_page
    page.clear_traffic()
    page.select_key(("project", "UART1", "SETUP"))
    page.read_reg()
    assert _wait_bus(qapp, page)
    t = next(x for x in reversed(page.txn_log) if x["op"] == "R")
    # measured: the wait in the queue, the round trip on the port and the bytes of both ways
    assert t["queue"] is not None and t["queue"] >= 0 and t["rtt"] > 0
    assert t["tx_n"] >= 2 and t["rx_n"] >= 10
    w = page.open_traffic()
    _pump_until(qapp, lambda: w.tree.topLevelItemCount() > 0, 2)
    n = w.tree.topLevelItemCount()
    w.tree.setCurrentItem(w.tree.topLevelItem(n - 1))
    assert "B)" in w.t_vals[1].text() and w.t_vals[0].text().endswith("ms")
    # request and response on rows of their own
    w.merge_chk.setChecked(False)
    ops = [w.tree.topLevelItem(i).text(4) for i in range(w.tree.topLevelItemCount())]
    assert "→ R" in ops and "← R" in ops and w.tree.topLevelItemCount() > n
    w.merge_chk.setChecked(True)
    assert w.tree.topLevelItemCount() == n
    # idle characters of the bridge: a run of them is one row, shown with "Idle Z"
    page._append_log("IDLE", "Z")
    page._append_log("IDLE", "Z")
    page._append_log("IDLE", "Z")
    _pump_until(qapp, lambda: False, 0.2)
    assert page.txn_log[-1]["op"] == "Z" and page.txn_log[-1]["n"] == 3
    assert not any(w.tree.topLevelItem(i).text(4) == "IDLE" for i in range(w.tree.topLevelItemCount()))
    w.idle_chk.setChecked(True)
    last = w.tree.topLevelItem(w.tree.topLevelItemCount() - 1)
    assert last.text(4) == "IDLE" and last.text(8) == "Z ×3"
    page._append_log("IDLE", "Z")
    assert last.text(8) == "Z ×4"
    assert all(r[4] != "IDLE" for r in _rows(page))     # not in the traffic card of the page
    w.close()


def test_board_id_and_auto_reconnect(qapp, no_dialogs):
    from axil_studio.project import ProjectContext
    from axil_studio.tools.debug_bridge import DebugBridgePage
    ctx = ProjectContext(qapp)
    ctx.project = Project.load(os.path.join(ROOT, "examples", "cmd_seq", "cmd_seq_demo.axproj.json"))
    page = DebugBridgePage(ctx)
    try:
        label, addr, expected = page.id_register()
        assert label.endswith(".ID") and expected == 0x5EC00200
        page.link.open(hexbus.SIM_PORT, 115200)
        page.link.ser._mem[addr] = expected
        page.port_cb.setCurrentText(hexbus.SIM_PORT)
        page._update_controls()
        assert _pump_until(qapp, lambda: page.board_id is not None and page.board_id["value"] is not None, 5)
        text, state = page.board_id_text()
        assert state == "ok" and "0x5EC0_0200 ✓" in text
        # another bitstream: the value differs
        page.link.ser._mem[addr] = 0x12345678
        page.read_board_id()
        assert _pump_until(qapp, lambda: page.board_id["value"] == 0x12345678, 5)
        assert page.board_id_text()[1] == "err"
        # the port goes away: the page waits for it and opens it again, the live watch goes on
        page.set_auto_reconnect(True)
        page.reconnect_timer.setInterval(50)
        page.add_watch([page._cur_key() or ("project", "SEQ0", "ID")])
        page.toggle_poll()
        assert page.poll_timer.isActive()
        ser = page.link.ser

        def gone(_n=1):
            raise OSError("device disconnected")
        ser.read = gone
        assert _pump_until(qapp, lambda: page._port_lost is not None, 3)
        p = page.open_connection()
        assert p.title.text() == "Port lost" and "Auto reconnect" in p.kv and "Dropped requests" in p.kv
        p.hide()
        assert _pump_until(qapp, lambda: page.link.connected and page._lost is None, 5)
        assert page._port_lost is None and page.poll_timer.isActive()
    finally:
        page.set_auto_reconnect(True)
        page.shutdown()
