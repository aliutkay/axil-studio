"""Sharing the Debug Bridge's link: the arbiter (link / exclusive / guard locks), requests that wait
for a lock instead of failing, the Debug Bridge page's live watch and register panel around them."""

import os
import sys
import threading
import time

import pytest

from axil_studio.core import arbiter as A
from tests.test_interfaces import _in_thread, _pump_until, _session, bridge  # noqa: F401  (fixture)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "interfaces", "sdk"))
import axil_client  # noqa: E402

U0, U1 = 0x60001000, 0x60002000


# ---------------------------------------------------------------- arbiter
def test_arbiter_modes():
    arb = A.Arbiter()
    changes = []
    arb.listeners.append(lambda: changes.append(len(arb.locks)))
    a = arb.acquire("a", A.EXCLUSIVE, [(0x100, 0x200)], ["IP_A"], "a")
    # another exclusive window next to it is fine, an overlapping one is not
    arb.acquire("b", A.EXCLUSIVE, [(0x200, 0x300)], ["IP_B"], "b")
    with pytest.raises(A.Blocked) as e:
        arb.acquire("b", A.EXCLUSIVE, [(0x1FC, 0x204)])
    assert e.value.lock is a
    # nobody gets the link while windows are held; a guard never conflicts
    with pytest.raises(A.Blocked):
        arb.acquire("c", A.LINK)
    g = arb.acquire("c", A.GUARD, [(0x100, 0x300)], ["ALL"], "c")
    # access: the window's owner and guards pass, the others are kept out of the window only
    assert arb.blocker("a", [0x104]) is None
    assert arb.blocker("b", [0x104]) is a and arb.blocker("b", [0x400]) is None
    assert arb.blocker("x", [], ranges=[(0x0, 0x1000)]) is not None      # a burst across a window
    assert arb.guards("a", [0x104, 0x500]) == [(g, [0x104])] and arb.guards("c", [0x104]) == []
    arb.release(owner="a")
    arb.release(owner="b")
    link = arb.acquire("c", A.LINK, label="capture")
    assert arb.holds_link("c") and arb.link_holder(exclude="x") is link
    assert arb.blocker("a", [0x999]) is link and arb.conflict("a", A.EXCLUSIVE, [(0, 4)]) is link
    assert arb.conflict("a", A.GUARD, [(0, 4)]) is None
    arb.clear()
    assert not arb.locks and changes[-1] == 0
    with pytest.raises(ValueError):
        arb.acquire("a", A.EXCLUSIVE, [])


# ---------------------------------------------------------------- service
def _client(qapp, page, ip="UART0"):
    return _in_thread(qapp, lambda: axil_client.AxilClient(page.service.port, _session(page, ip)))


def _bg(fn):
    """Start a blocking client call in a thread; returns the box its result / error lands in."""
    box = {}

    def run():
        try:
            box["value"] = fn()
        except Exception as exc:  # noqa: BLE001
            box["error"] = exc
    th = threading.Thread(target=run, daemon=True)
    th.start()
    box["thread"] = th
    return box


def test_exclusive_lock_keeps_others_out_of_its_window_only(qapp, bridge, no_dialogs):
    page = bridge
    c0, c1 = _client(qapp, page, "UART0"), _client(qapp, page, "UART1")
    assert "scoped_lock" in c0.features
    lid = _in_thread(qapp, lambda: c0.lock(scope="UART0", label="load"))
    assert isinstance(lid, int) and page._exclusive is None and page.conn_btn.isEnabled()
    assert not page.lock_pill.isHidden() and page.lock_pill.text().startswith("EXCLUSIVE · load")
    # the other interface reaches its own IP at once, UART0's window waits / fails
    _in_thread(qapp, lambda: c1.write(0x10, 7))
    assert page.link.mem[U1 + 0x10] == 7
    c1.wait_ms = 0
    with pytest.raises(axil_client.AxilError) as e:
        _in_thread(qapp, lambda: c1.read(addr=U0 + 0x10))
    assert e.value.code == "busy"
    # the Debug Bridge's own register panel is kept out of that window too
    assert page._locked_out([U0 + 0x10], quiet=True) and not page._locked_out([U1 + 0x10], quiet=True)
    # a waiting request runs as soon as the lock goes
    c1.wait_ms = 5000
    box = _bg(lambda: c1.read(addr=U0 + 0x10))
    _pump_until(qapp, lambda: page.service._parked, 2)
    assert page.service._parked and "value" not in box
    _in_thread(qapp, lambda: c0.unlock(lid))
    assert _pump_until(qapp, lambda: not box["thread"].is_alive(), 5)
    assert "error" not in box and not page.service._parked and page.lock_pill.isHidden()
    c0.close()
    c1.close()


def test_link_lock_waits_and_pauses_the_live_watch(qapp, bridge, no_dialogs):
    page = bridge
    c0, c1 = _client(qapp, page, "UART0"), _client(qapp, page, "UART1")
    page.add_watch([("project", "UART1", "SETUP")])
    page.period_sp.setValue(50)
    page.toggle_poll()
    assert page.poll_timer.isActive()
    _in_thread(qapp, lambda: c0.lock(label="line capture"))
    assert page._exclusive is not None and not page.conn_btn.isEnabled()
    assert page.poll_timer.isActive()                       # paused, not stopped
    n = page.watch[0]["count"]
    _pump_until(qapp, lambda: False, 0.2)
    assert page.watch[0]["count"] == n and "paused" in page.watch_info.text()
    # a request of another interface waits for the link instead of failing at once
    box = _bg(lambda: c1.read(0x10))
    _pump_until(qapp, lambda: page.service._parked, 2)
    assert "value" not in box and "error" not in box
    _in_thread(qapp, c0.unlock)
    assert _pump_until(qapp, lambda: not box["thread"].is_alive(), 5) and "error" not in box
    assert _pump_until(qapp, lambda: page.watch[0]["count"] > n, 3)   # the watch goes on by itself
    page.toggle_poll()
    # a waiting request that does not get the link in time is answered "busy"
    _in_thread(qapp, lambda: c0.lock(label="line capture"))
    assert page.lock_pill.text().startswith("LINK · ")
    t0 = time.time()
    with pytest.raises(axil_client.AxilError) as e:
        _in_thread(qapp, lambda: c1.request("read", offset=0, wait=150))
    assert e.value.code == "busy" and "line capture" in str(e.value) and time.time() - t0 >= 0.14
    # the holder's socket goes: its lock and everything waiting for it go too
    c0.close()
    assert _pump_until(qapp, lambda: page._exclusive is None, 3)
    assert _in_thread(qapp, lambda: c1.read(0x10)) is not None
    c1.close()


def test_guard_warns_instead_of_locking(qapp, bridge, no_dialogs):
    page = bridge
    c0, c1 = _client(qapp, page, "UART0"), _client(qapp, page, "UART1")
    ev0, ev1 = [], []
    c0.on_event = ev0.append
    c1.on_event = ev1.append
    gid = _in_thread(qapp, lambda: c0.lock(scope="UART0", mode="guard", label="autonomous test"))
    assert gid is not None
    # nobody is kept out: the write goes through, with a warning to both sides
    _in_thread(qapp, lambda: c1.write(addr=U0 + 0x10, value=3))
    assert page.link.mem[U0 + 0x10] == 3
    assert _pump_until(qapp, lambda: any(e["event"] == "guard_write" for e in ev0), 3)
    assert _pump_until(qapp, lambda: any(e["event"] == "guard_warning" for e in ev1), 3)
    # reads inside a guard are silent; the guard does not keep anyone from an exclusive lock either
    ev1.clear()
    _in_thread(qapp, lambda: c1.read(addr=U0 + 0x10))
    lid = _in_thread(qapp, lambda: c1.lock(scope="UART0"))
    _in_thread(qapp, lambda: c1.unlock(lid))
    assert not any(e["event"] == "guard_warning" for e in ev1)
    # the Debug Bridge asks first (no_dialogs answers yes) and tells the guard's owner
    ev0.clear()
    assert page._guard_ok([U0 + 0x10])
    assert _pump_until(qapp, lambda: any(e["event"] == "guard_write" for e in ev0), 3)
    _in_thread(qapp, lambda: c0.unlock(gid))
    assert not page.arbiter.locks
    c0.close()
    c1.close()


def test_disconnect_drops_locks_and_waiting_requests(qapp, bridge, no_dialogs):
    page = bridge
    c0, c1 = _client(qapp, page, "UART0"), _client(qapp, page, "UART1")
    ev0 = []
    c0.on_event = ev0.append
    _in_thread(qapp, c0.lock)
    box = _bg(lambda: c1.read(0x10))
    _pump_until(qapp, lambda: page.service._parked, 2)
    page.link.connected = False
    page._update_controls()
    assert _pump_until(qapp, lambda: not box["thread"].is_alive(), 3)
    assert box["error"].code == "not_connected" and not page.arbiter.locks
    assert _pump_until(qapp, lambda: any(e["event"] == "locks_lost" for e in ev0), 3)
    c0.close()
    c1.close()


def test_waiting_link_lock_is_not_starved(qapp, bridge, no_dialogs):
    page = bridge
    c0, c1, c2 = (_client(qapp, page, ip) for ip in ("UART0", "UART1", "UART1"))
    lid = _in_thread(qapp, lambda: c0.lock(scope="UART0"))
    box = _bg(lambda: c1.lock(label="capture", wait=5000))          # waits for UART0's window
    _pump_until(qapp, lambda: page.service._parked, 2)
    # a new window lock waits behind the link request instead of jumping ahead
    c2.wait_ms = 0
    with pytest.raises(axil_client.AxilError) as e:
        _in_thread(qapp, lambda: c2.lock(scope="UART1"))
    assert e.value.code == "busy"
    _in_thread(qapp, lambda: c0.unlock(lid))
    assert _pump_until(qapp, lambda: not box["thread"].is_alive(), 5) and "error" not in box
    assert page.service.lock_owner is not None
    for c in (c0, c1, c2):
        c.close()


def test_force_release_from_the_lock_badge(qapp, bridge, no_dialogs):
    page = bridge
    c0, c1 = _client(qapp, page, "UART0"), _client(qapp, page, "UART1")
    ev0 = []
    c0.on_event = ev0.append
    _in_thread(qapp, lambda: c0.lock(label="hung capture"))
    box = _bg(lambda: c1.read(0x10))                     # waits for the link
    _pump_until(qapp, lambda: page.service._parked, 2)
    assert page._exclusive is not None and not page.lock_pill.isHidden()
    assert page.force_release()                          # no_dialogs: the user says yes
    assert not page.arbiter.locks and page._exclusive is None and page.lock_pill.isHidden()
    assert _pump_until(qapp, lambda: not box["thread"].is_alive(), 3) and "error" not in box
    assert _pump_until(qapp, lambda: any(e["event"] == "locks_lost" and e["reason"] == "forced" for e in ev0), 3)
    _in_thread(qapp, c0.unlock)                          # the late unlock of the owner does no harm
    c0.close()
    c1.close()
