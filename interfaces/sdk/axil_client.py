"""Client of the AXIL Studio IP interface service (protocol 1). One file, standard library only:
copy it next to an interface application, or rely on AXIL Studio, which puts this folder on the
PYTHONPATH of every interface it starts.

    from axil_client import AxilClient, AxilError

    client = AxilClient.from_env()          # AXIL Studio passes the port and the session token
    print(client.ip["name"], hex(client.ip["base"]))
    v = client.read(0x08)                   # offset from the IP's base address
    client.write(0x0C, 0x41)
    client.on_event = lambda ev: print(ev)  # "connection", "ip", "ip_removed", "theme", "raise", "closing"

    words = client.read_burst(0x400, 256)   # one hexbus burst (A<addr>R<count>)
    client.lock()                           # periodic scan: the FPGA reads by itself (hbauto)
    client.periodic_start([0x110, 0x3C], period=50_000, on_sample=lambda addr, value: ...)
    client.periodic_stop(); client.unlock()

Sharing the link with the Debug Bridge and the other interfaces (locks):
    lock()                              the whole link: nobody else reaches the board meanwhile
                                        (line capture, periodic scan: the most throughput)
    lock(scope="CMD_SEQ0")              exclusive: only this IP's (or sequencer's own) registers;
                                        the rest of the board stays reachable for the others
    lock(scope=[{"name": "A429_0", "tree": True}], mode="guard")
                                        guard: nobody is kept out, but a write by someone else
                                        inside it warns both sides ("guard_write" event)
    with client.locked(scope="CMD_SEQ0"): ...       released however the block ends
A request that meets someone else's lock waits for it up to `wait_ms` (default 3000 ms in
Studio) before it fails with "busy"; set client.wait_ms = 0 to fail at once.

Every call blocks until AXIL Studio answers; it is safe to call from several threads (the answers
are matched to the requests). Errors from Studio raise AxilError with a code:
    not_connected  the Debug Bridge is not connected to the board
    busy           another IP interface holds the link or this register window (lock) and did
                   not let go within wait_ms
    bus            the bus access failed (timeout, AXI error ...)
    ip_removed     the IP is no longer in the address map
    bad_request, unknown_op, bad_token, no_session, closed
"""

import json
import os
import queue
import socket
import threading

PROTOCOL = 1
ACCESS_OPS = {"read", "write", "batch", "read_until", "read_burst", "lock"}
ENV_PORT, ENV_TOKEN, ENV_LANG = "AXIL_STUDIO_PORT", "AXIL_STUDIO_TOKEN", "AXIL_STUDIO_LANG"


class AxilError(Exception):
    def __init__(self, code, message=""):
        super().__init__(message or code)
        self.code = code


class AxilClient:
    def __init__(self, port, token, host="127.0.0.1", timeout=30.0, name=""):
        self.timeout = timeout
        self.sock = socket.create_connection((host, int(port)), timeout=10.0)
        self.sock.settimeout(None)
        self._wlock = threading.Lock()
        self._plock = threading.Lock()
        self._pending = {}          # id -> [event, response]
        self._next = 0
        self._closed = False
        self._on_event = None
        self._early = []            # events that came before on_event was set
        self._on_sample = None      # periodic scan: callable(addr, value) on the reader thread
        self.periodic_q = queue.Queue()   # (addr, value) when no on_sample is given
        self.periodic_active = False
        self.wait_ms = None         # None: Studio's default; 0: "busy" at once when locked out
        self.features = []
        self.locks = []             # every lock in Studio now (the "locks" event keeps it current)
        self._reader = threading.Thread(target=self._read_loop, daemon=True)
        self._reader.start()
        hello = self.request("hello", token=token, protocol=PROTOCOL, client=name)
        self.protocol = hello.get("protocol")
        self.studio_version = hello.get("studio", "")
        self.ip = hello["ip"]
        self.connected = bool(hello.get("connected"))
        self.port = hello.get("port", "")
        self.lang = hello.get("lang", "en")
        self.theme = hello.get("theme", {})
        self.settings = hello.get("settings", {})
        self.features = list(hello.get("features", []))   # "scoped_lock", "guard", "wait", "lock_events"
        self.locks = list(hello.get("locks", []))

    @staticmethod
    def from_env(name=""):
        """Connect with the port and token AXIL Studio passed to this process."""
        port, token = os.environ.get(ENV_PORT), os.environ.get(ENV_TOKEN)
        if not port or not token:
            raise AxilError("no_studio", "This program is an AXIL Studio IP interface: open it from the "
                                         "UART-to-AXI Debug Bridge.")
        return AxilClient(port, token, name=name)

    # ------------------------------------------------------------ transport
    def _read_loop(self):
        buf = b""
        try:
            while True:
                data = self.sock.recv(65536)
                if not data:
                    break
                buf += data
                while b"\n" in buf:
                    line, buf = buf.split(b"\n", 1)
                    if line.strip():
                        self._dispatch(json.loads(line.decode("utf-8")))
        except (OSError, ValueError):
            pass
        with self._plock:
            closed_by_us = self._closed
            self._closed = True
            for slot in self._pending.values():
                if slot[1] is None:        # an answer that came before the close stays
                    slot[1] = {"ok": False, "error": {"code": "closed", "message": "AXIL Studio closed the connection"}}
                slot[0].set()
        if not closed_by_us:
            self._event({"event": "closing"})

    def _dispatch(self, msg):
        if "event" in msg:
            ev = msg["event"]
            if ev == "periodic":       # many per second: not passed to on_event
                cb = self._on_sample
                for addr, value in msg.get("samples", []):
                    if cb is not None:
                        try:
                            cb(addr, value)
                        except Exception:  # noqa: BLE001
                            pass
                    else:
                        self.periodic_q.put((addr, value))
                return
            if ev in ("periodic_stopped", "periodic_error"):
                self.periodic_active = False
            if ev == "connection":
                self.connected = bool(msg.get("connected"))
                self.port = msg.get("port", "")
            elif ev == "ip":
                self.ip = msg.get("ip", self.ip)
            elif ev == "theme":
                self.theme = msg.get("theme", self.theme)
            elif ev == "locks":
                self.locks = msg.get("locks", [])
            self._event(msg)
            return
        with self._plock:
            slot = self._pending.get(msg.get("id"))
        if slot is not None:
            slot[1] = msg
            slot[0].set()

    @property
    def on_event(self):
        return self._on_event

    @on_event.setter
    def on_event(self, cb):
        """callable(dict), called on the reader thread. Events that came before it was set (e.g.
        "raise" or "closing" while the window was being built) are delivered now."""
        with self._plock:
            self._on_event = cb
            early, self._early = self._early, []
        for msg in early:
            self._event(msg)

    def _event(self, msg):
        with self._plock:
            cb = self._on_event
            if cb is None:
                self._early.append(msg)
                return
        try:
            cb(msg)
        except Exception:  # noqa: BLE001  (an interface bug must not stop the reader)
            pass

    def request(self, op, timeout=None, **args):
        if op in ACCESS_OPS and "wait" not in args and self.wait_ms is not None:
            args["wait"] = int(self.wait_ms)
        if timeout is None and args.get("wait"):
            timeout = self.timeout + args["wait"] / 1000      # a parked request answers late
        with self._plock:
            if self._closed:
                raise AxilError("closed", "AXIL Studio closed the connection")
            self._next += 1
            rid = self._next
            slot = [threading.Event(), None]
            self._pending[rid] = slot
        data = (json.dumps(dict(args, id=rid, op=op)) + "\n").encode("utf-8")
        try:
            with self._wlock:
                try:
                    self.sock.sendall(data)
                except OSError as exc:
                    raise AxilError("closed", f"AXIL Studio closed the connection: {exc}") from exc
            if not slot[0].wait(self.timeout if timeout is None else timeout):
                raise AxilError("timeout", f"no answer to '{op}'")
        finally:
            with self._plock:
                self._pending.pop(rid, None)
        msg = slot[1]
        if not msg.get("ok"):
            err = msg.get("error") or {}
            raise AxilError(err.get("code", "error"), err.get("message", ""))
        return msg.get("result")

    def close(self):
        with self._plock:
            self._closed = True
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        self.sock.close()

    # ------------------------------------------------------------ register access
    @staticmethod
    def _where(offset, addr):
        return {"addr": addr} if addr is not None else {"offset": offset}

    def read(self, offset=0, addr=None, quiet=False):
        """Read a register: offset from the IP's base, or an absolute address."""
        return self.request("read", quiet=quiet, **self._where(offset, addr))

    def write(self, offset=0, value=0, addr=None, quiet=False):
        self.request("write", value=int(value) & 0xFFFFFFFF, quiet=quiet, **self._where(offset, addr))

    def batch(self, steps, quiet=False):
        """steps: [("read", offset) | ("write", offset, value)] run back to back; returns the values
        read (None for writes). Dicts with addr / offset / value work too."""
        ops = []
        for st in steps:
            if isinstance(st, dict):
                ops.append(st)
            elif st[0] == "read":
                ops.append({"op": "read", "offset": st[1]})
            else:
                ops.append({"op": "write", "offset": st[1], "value": int(st[2]) & 0xFFFFFFFF})
        return self.request("batch", ops=ops, quiet=quiet)

    def read_until(self, offset, mask, value, max_reads=256, addr=None, quiet=True):
        """Read one register up to max_reads times; stops after the first word with
        (word & mask) == value (e.g. a FIFO's EMPTY flag). Returns every word read."""
        return self.request("read_until", mask=mask, value=value, max=max_reads, quiet=quiet,
                            **self._where(offset, addr))

    def read_burst(self, offset=0, count=1, inc=True, addr=None, quiet=True):
        """`count` words with one hexbus burst: from consecutive addresses (inc) or `count` times
        from the same address (a FIFO). Needs AXIL Studio with hbauto (older versions answer
        AxilError "unknown_op"; batch() of consecutive reads is then the fallback)."""
        return self.request("read_burst", count=int(count), inc=bool(inc), quiet=quiet,
                            **self._where(offset, addr))

    def periodic_start(self, addrs, period, on_sample=None, offsets=False):
        """The FPGA reads `addrs` (1..16 absolute addresses, or IP offsets with offsets=True)
        every `period` FPGA clock cycles by itself, until periodic_stop() or any other access
        of the link (then a "periodic_stopped" event comes). Call lock() first. Every value
        calls on_sample(addr, value) on the reader thread, or goes to periodic_q."""
        items = [{"offset": int(a)} if offsets else int(a) & 0xFFFFFFFF for a in addrs]
        self._on_sample = on_sample
        self.request("periodic_start", addrs=items, period=int(period))
        self.periodic_active = True

    def periodic_stop(self):
        self.periodic_active = False
        self.request("periodic_stop")

    # ------------------------------------------------------------ Debug Bridge
    def lock(self, scope=None, mode=None, wait=None, label=None):
        """Take a lock; returns its id (for unlock), None from a Studio without scoped locks.

        scope None: the whole link (mode "link"): nobody else reaches the board, the Debug Bridge's
            live watch pauses; needed for periodic_start. Use it for line capture and the like.
        scope: an IP / sequencer name, {"name": ..., "tree": True} (a sequencer with its IPs),
            {"offset" | "addr": ..., "size": bytes}, or a list of them; mode "exclusive" (default:
            the others are kept out of these registers only) or "guard" (nobody is kept out; a
            write by someone else inside it is reported to both sides).
        wait: ms to wait for a conflicting lock to go (default wait_ms / Studio's default).
        A Studio without scoped locks: "exclusive" takes the whole link, "guard" is skipped."""
        args = {}
        if wait is not None:
            args["wait"] = int(wait)
        if label:
            args["label"] = str(label)
        if scope is not None and "scoped_lock" in self.features:
            args["scope"] = scope if isinstance(scope, list) else [scope]
            args["mode"] = mode or "exclusive"
        elif scope is not None and (mode or "exclusive") == "guard":
            return None                     # older Studio: a guard cannot be had; nothing to keep out
        res = self.request("lock", **args)
        return res.get("lock") if isinstance(res, dict) else None

    def unlock(self, lock=None):
        """Release one lock (the id lock() returned) or, with None, every lock of this client."""
        if lock is None:
            self.request("unlock")
        else:
            self.request("unlock", lock=int(lock))

    def locked(self, scope=None, mode=None, wait=None, label=None):
        """Context manager: `with client.locked(scope="CMD_SEQ0"): ...`."""
        client = self

        class _Locked:
            def __enter__(self):
                skipped = scope is not None and (mode or "exclusive") == "guard" \
                    and "scoped_lock" not in client.features
                self.id = client.lock(scope, mode, wait, label)
                self.held = not skipped
                return self.id

            def __exit__(self, *exc):
                if self.held:
                    try:
                        client.unlock(self.id)      # None (older Studio): its one link lock
                    except AxilError:
                        pass
                return False
        return _Locked()

    def show_register(self, register=None):
        """Select a register of this IP in the Debug Bridge and bring it to the front."""
        self.request("show_register", register=register)

    def add_config(self, rows):
        """rows: [(register name, value)] added to the Debug Bridge config list."""
        self.request("add_config", rows=[{"register": r, "value": int(v)} for r, v in rows])

    def status(self, text):
        self.request("status", text=str(text))

    def log(self, text):
        """A line in the Debug Bridge traffic log."""
        self.request("log", text=str(text))

    def get_settings(self, ip=None):
        """Values kept in the project for this IP instance, or (ip=name) for a peer."""
        if ip:
            return self.request("settings_get", ip=ip)
        self.settings = self.request("settings_get")
        return self.settings

    def set_settings(self, ip=None, **values):
        """Store values (JSON types) in the project for this IP instance, or (ip=name) for a peer;
        a value None removes the key."""
        if ip:
            self.request("settings_set", ip=ip, values=values)
            return
        self.request("settings_set", values=values)
        self.settings.update(values)
        for k in [k for k, v in values.items() if v is None]:
            self.settings.pop(k, None)

    def peers(self):
        """The other IP instances (same project) that use the same interface: their name, base,
        register map and stored settings. Their registers are reached by absolute address."""
        return self.request("peers")

    def address_map(self):
        """Every entry of the address map: name, kind ("ip", "external", "subsystem", "cmd_seq"),
        base, window, parent subsystem and register map. Needs AXIL Studio 0.1.28 or later
        (older versions answer AxilError "unknown_op")."""
        return self.request("address_map")

    def refresh_ip(self):
        self.ip = self.request("ip")
        return self.ip


class Link:
    """read(addr) / write(addr, value) on absolute addresses through the client, for code written
    against a plain bus link."""

    def __init__(self, client, quiet=True):
        self.client, self.quiet = client, quiet

    def read(self, addr):
        return self.client.read(addr=addr, quiet=self.quiet)

    def write(self, addr, value):
        self.client.write(addr=addr, value=value, quiet=self.quiet)
