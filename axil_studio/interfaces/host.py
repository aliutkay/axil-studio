"""The Debug Bridge side of IP interfaces: the local service an interface connects to, the
launcher that starts interface applications, and the settings of the interface folders.

Protocol (version 1): one JSON object per line (UTF-8) over TCP on 127.0.0.1. The interface sends
requests {"id": n, "op": ..., ...}; Studio answers {"id": n, "ok": true, "result": ...} or
{"id": n, "ok": false, "error": {"code": ..., "message": ...}} in the order the requests came, and
sends events {"event": ...} at any time. The first request must be "hello" with the session token
Studio passed to the process (environment AXIL_STUDIO_TOKEN). See interfaces/README.md.
"""

import json
import os
import secrets
import threading
import time

from PySide6.QtCore import (QCoreApplication, QEventLoop, QObject, QProcess, QProcessEnvironment, QSettings,
                            QTimer, Signal)
from PySide6.QtNetwork import QAbstractSocket, QHostAddress, QTcpServer

from axil_studio import APP_VERSION, interfaces, theme
from axil_studio.core import arbiter as A
from axil_studio.core.hexbus import run_batch
from axil_studio.core.model import hex32
from axil_studio.i18n import language, tr

ENV_PORT, ENV_TOKEN, ENV_LANG = "AXIL_STUDIO_PORT", "AXIL_STUDIO_TOKEN", "AXIL_STUDIO_LANG"
MAX_LINE = 4 * 1024 * 1024
MAX_UNTIL = 4096
MAX_BURST = 0xFFFFFF            # hbauto R<count>: 24-bit beat counter
MAX_SCAN = 16                   # hbauto scan list
DEFAULT_WAIT_MS = 3000          # how long a blocked request waits for a lock to go before "busy"
MAX_WAIT_MS = 600_000
FEATURES = ["scoped_lock", "guard", "wait", "lock_events"]


def settings_folders():
    v = QSettings().value(interfaces.SETTINGS_KEY, []) or []
    return [str(x) for x in (v if isinstance(v, list) else [v]) if x]


def set_settings_folders(folders):
    QSettings().setValue(interfaces.SETTINGS_KEY, list(folders))


def discover(ctx):
    """Interfaces visible from a project context: settings folders, open libraries, built-in."""
    libs = [lib.path for lib in getattr(ctx, "libraries", []) if getattr(lib, "path", None)]
    return interfaces.discover(settings_folders(), libs)


def theme_info():
    m = theme.manager()
    return {"dark": bool(m.dark), "tokens": dict(m.tokens)}


class RequestError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


class Session:
    """One running interface application for one IP of the Debug Bridge."""

    def __init__(self, token, iface, group, ip_name):
        self.token, self.iface, self.group, self.ip_name = token, iface, group, ip_name
        self.process = None
        self.socket = None
        self.buf = b""
        self.stderr = b""
        self.pending_raise = False

    @property
    def key(self):
        return (self.group, self.ip_name)

    @property
    def running(self):
        return self.process is not None and self.process.state() != QProcess.ProcessState.NotRunning


class InterfaceService(QObject):
    """Local service of one Debug Bridge page. `host` is the DebugBridgePage."""

    _periodic_ready = Signal()          # hexbus reader thread -> GUI thread: samples to send

    def __init__(self, host):
        super().__init__(host)
        self.host = host
        self.server = QTcpServer(self)
        self.server.newConnection.connect(self._accept)
        self.sessions = {}              # token -> Session
        self.arb = getattr(host, "arbiter", None) or A.Arbiter()   # who holds which part of the link (shared with the page)
        self.arb.listeners.append(self._locks_changed)
        self.periodic_owner = None      # Session that started the FPGA periodic scan
        self._parked = []               # requests waiting for a lock to go (arrival order)
        self._retrying = self._retry_again = False
        self._park_timer = QTimer(self)
        self._park_timer.setInterval(50)
        self._park_timer.timeout.connect(self._expire_parked)
        self._pbuf = []                 # [[addr, value] | "error"] collected on the reader thread
        self._plock = threading.Lock()
        self._periodic_ready.connect(self._flush_periodic)
        host.connection_changed.connect(self._on_connection)
        host.ctx.modified.connect(self._on_project)
        host.ctx.replaced.connect(self._on_project)
        theme.manager().changed.connect(self._on_theme)

    # ------------------------------------------------------------ launching
    @property
    def port(self):
        return self.server.serverPort()

    def _listen(self):
        if not self.server.isListening() and not self.server.listen(QHostAddress.SpecialAddress.LocalHost, 0):
            raise RuntimeError(tr("The local interface service could not start: {0}").format(self.server.errorString()))

    def session_for(self, group, ip_name):
        return next((s for s in self.sessions.values() if s.key == (group, ip_name) and s.running), None)

    def open(self, iface, group, ip_name):
        """Start the interface for an IP, or bring its window to the front when it runs."""
        s = self.session_for(group, ip_name)
        if s is not None:
            if s.socket is not None:
                self._send(s, {"event": "raise"})
            else:
                s.pending_raise = True
            return s
        self._listen()
        token = secrets.token_hex(16)
        s = Session(token, iface, group, ip_name)
        p = QProcess(self)
        env = QProcessEnvironment.systemEnvironment()
        env.insert(ENV_PORT, str(self.port))
        env.insert(ENV_TOKEN, token)
        env.insert(ENV_LANG, language())
        env.insert("PYTHONPATH", os.pathsep.join([interfaces.SDK_DIR] + [x for x in [env.value("PYTHONPATH")] if x]))
        env.insert("PYTHONIOENCODING", "utf-8")
        p.setProcessEnvironment(env)
        p.setWorkingDirectory(iface.folder)
        p.readyReadStandardError.connect(lambda s=s: self._stderr(s))
        p.finished.connect(lambda code, _st, s=s: self._finished(s, code))
        p.errorOccurred.connect(lambda err, s=s: self._proc_error(s, err))
        s.process = p
        self.sessions[token] = s
        argv = iface.argv()
        self.host._log.emit("INFO", tr("Starting {0} for {1}: {2}").format(iface.label(language()), ip_name, " ".join(argv)))
        p.start(argv[0], argv[1:])
        return s

    def _stderr(self, s):
        s.stderr = (s.stderr + bytes(s.process.readAllStandardError()))[-8000:]

    def _proc_error(self, s, err):
        if err == QProcess.ProcessError.FailedToStart:
            self.host._log.emit("ERR", tr("{0} could not start: {1}").format(s.iface.label(language()),
                                                                             s.process.errorString()))
            self._drop(s)

    def _finished(self, s, code):
        tail = s.stderr.decode("utf-8", "replace").strip().splitlines()[-6:]
        if code and not getattr(self, "_shutting_down", False):
            self.host._log.emit("ERR", tr("{0} closed with exit code {1}").format(s.iface.label(language()), code)
                                + ("\n" + "\n".join(tail) if tail else ""))
        self._drop(s)

    @property
    def lock_owner(self):
        """The session holding the whole link (None: nobody)."""
        lk = self.arb.link_holder()
        return lk.owner if lk is not None and isinstance(lk.owner, Session) else None

    def _drop(self, s):
        self._forget(s)
        if s.socket is not None:
            s.socket.disconnectFromHost()
            s.socket = None
        self.sessions.pop(s.token, None)

    def shutdown(self, wait_ms=1500):
        """Studio closes: tell every interface, then end the ones that do not quit."""
        self._shutting_down = True
        socks = [s.socket for s in self.sessions.values() if s.socket is not None]
        for sock in socks:
            self._write(sock, {"event": "closing"})
        # let the event loop send them (a blocking wait would hold the data in the socket)
        def _pending():
            for sk in list(socks):
                try:
                    if sk.state() == QAbstractSocket.SocketState.ConnectedState and sk.bytesToWrite():
                        return True
                except RuntimeError:
                    socks.remove(sk)
            return False
        deadline = time.monotonic() + 0.5
        while _pending() and time.monotonic() < deadline:
            QCoreApplication.processEvents(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents, 20)
        deadline = time.monotonic() + wait_ms / 1000
        while any(s.running for s in self.sessions.values()) and time.monotonic() < deadline:
            QCoreApplication.processEvents(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents, 20)
            time.sleep(0.01)
        for s in list(self.sessions.values()):
            if s.process is not None and s.running:
                if not s.process.waitForFinished(10):
                    s.process.kill()
                    s.process.waitForFinished(500)
        self.sessions.clear()
        self.server.close()

    # ------------------------------------------------------------ connections
    def _accept(self):
        while self.server.hasPendingConnections():
            sock = self.server.nextPendingConnection()
            state = {"session": None, "buf": b""}
            sock.readyRead.connect(lambda sock=sock, st=state: self._read(sock, st))
            sock.disconnected.connect(lambda sock=sock, st=state: self._closed(sock, st))

    def _closed(self, sock, state):
        s = state["session"]
        if s is not None:
            if s.socket is sock:
                self._forget(s)
                s.socket = None
        try:
            sock.deleteLater()
        except RuntimeError:
            pass

    def _read(self, sock, state):
        state["buf"] += bytes(sock.readAll())
        if len(state["buf"]) > MAX_LINE:
            sock.disconnectFromHost()
            return
        while b"\n" in state["buf"]:
            line, state["buf"] = state["buf"].split(b"\n", 1)
            if not line.strip():
                continue
            try:
                req = json.loads(line.decode("utf-8"))
                if not isinstance(req, dict):
                    raise ValueError("a request is a JSON object")
            except ValueError as exc:
                self._write(sock, {"id": None, "ok": False, "error": {"code": "bad_request", "message": str(exc)}})
                continue
            self._handle(sock, state, req)

    def _write(self, sock, obj):
        if sock is None:
            return
        try:
            if sock.state() == QAbstractSocket.SocketState.ConnectedState:
                sock.write((json.dumps(obj, ensure_ascii=False) + "\n").encode("utf-8"))
        except RuntimeError:
            pass

    def _send(self, s, obj):
        self._write(s.socket, obj)

    def _reply(self, sock, rid, result=None, error=None, warning=None):
        if error is None:
            msg = {"id": rid, "ok": True, "result": result}
            if warning:
                msg["warning"] = warning
            self._write(sock, msg)
        else:
            code = getattr(error, "code", "error")
            self._write(sock, {"id": rid, "ok": False, "error": {"code": code, "message": str(error)}})

    # ------------------------------------------------------------ requests
    def _handle(self, sock, state, req):
        rid, op = req.get("id"), req.get("op")
        s = state["session"]
        if op == "hello":
            s = self.sessions.get(str(req.get("token", "")))
            if s is None:
                self._reply(sock, rid, error=RequestError("bad_token", tr("Unknown session token")))
                sock.disconnectFromHost()
                return
            try:
                info = self._hello(s)
            except RequestError as exc:
                self._reply(sock, rid, error=exc)
                return
            state["session"] = s
            s.socket = sock
            self._reply(sock, rid, info)
            if s.pending_raise:
                s.pending_raise = False
                self._send(s, {"event": "raise"})
            return
        if s is None:
            self._reply(sock, rid, error=RequestError("no_session", tr("Send hello first")))
            return
        try:
            handler = getattr(self, "_op_" + str(op), None)
            if handler is None:
                raise RequestError("unknown_op", tr("Unknown request '{0}'").format(op))
            handler(s, sock, rid, req)
        except RequestError as exc:
            self._reply(sock, rid, error=exc)
        except (KeyError, TypeError, ValueError) as exc:
            self._reply(sock, rid, error=RequestError("bad_request", str(exc)))

    def _ip(self, s):
        ip = self.host.find_ip(s.group, s.ip_name)
        if ip is None:
            raise RequestError("ip_removed", tr("{0} is no longer in the address map").format(s.ip_name))
        return ip

    def ip_info(self, s):
        ip = self._ip(s)
        d = ip.to_dict()
        d.pop("regspec", None)
        d["base"] = ip.base
        d["group"] = s.group
        return d

    def _hello(self, s):
        return {"protocol": interfaces.PROTOCOL, "studio": APP_VERSION, "ip": self.ip_info(s),
                "connected": bool(self.host.link.connected), "port": self.host.port_name(),
                "lang": language(), "theme": theme_info(), "settings": self._settings(s),
                "features": list(FEATURES), "locks": self._lock_list()}

    def _addr(self, s, req):
        if "addr" in req:
            return int(req["addr"]) & 0xFFFFFFFF
        off = int(req["offset"])
        if off < 0:
            raise RequestError("bad_request", "negative offset")
        return (self._ip(s).base + off) & 0xFFFFFFFF

    def _check_link(self, s=None):
        if not self.host.link.connected:
            raise RequestError("not_connected", tr("The Debug Bridge is not connected"))

    # ------------------------------------------------------------ locks and waiting
    @staticmethod
    def _wait_ms(req):
        w = req.get("wait")
        return DEFAULT_WAIT_MS if w is None else max(0, min(MAX_WAIT_MS, int(w)))

    def _busy(self, lk):
        return RequestError("busy", tr("{0} is locked by {1} ({2})").format(lk.what(), lk.label, lk.mode))

    def _link_waiting(self, item, parked):
        """Another session already waits for the whole link: a new lock waits behind it, so a stream
        of short window locks cannot keep a line capture from ever starting."""
        return item["kind"] == "lock" and any(
            p["kind"] == "lock" and p["mode"] == A.LINK and p["s"] is not item["s"] for p in parked)

    def _blocker(self, item):
        """The lock that keeps a parked or new request from running now (None: it can run)."""
        if item["kind"] == "lock":
            return self.arb.conflict(item["s"], item["mode"], item["ranges"])
        return self.arb.blocker(item["s"], item["addrs"], item.get("ranges", ()))

    def _submit(self, item, req):
        """Run a request now, or park it until the lock in its way goes (at most `wait` ms)."""
        s = item["s"]
        behind = any(p["s"] is s for p in self._parked) \
            or self._link_waiting(item, self._parked)       # keep one session's requests in order
        lk = None if behind else self._blocker(item)
        if not behind and lk is None:
            self._start(item)
            return
        wait = self._wait_ms(req)
        if wait == 0:
            lk = lk or self._blocker(item) or next((p.get("lock") for p in self._parked
                                                    if p["kind"] == "lock" and p["mode"] == A.LINK), None)
            if lk is None:
                raise RequestError("busy", tr("An earlier request of this interface is still waiting"))
            raise self._busy(lk)
        item["deadline"] = time.monotonic() + wait / 1000
        item["lock"] = lk
        self._parked.append(item)
        if not self._park_timer.isActive():
            self._park_timer.start()

    def _start(self, item):
        if item["kind"] == "lock":
            self._grant(item)
            return
        if not self.host.link.connected:
            self._reply(item["sock"], item["rid"], error=RequestError(
                "not_connected", tr("The Debug Bridge is not connected")))
            return
        warning = self._guard_notice(item["s"], [a for a, _v in item.get("writes", ())])
        self._run(item["s"], item["sock"], item["rid"], item["job"], writes=item.get("writes", ()),
                  quiet=item.get("quiet", False), warning=warning)

    def _retry_parked(self):
        if self._retrying:
            self._retry_again = True
            return
        self._retrying = True
        try:
            while True:
                self._retry_again = False
                waiting = set()
                for item in list(self._parked):
                    if item["s"] in waiting or item not in self._parked:
                        continue
                    ahead = self._parked[:self._parked.index(item)]
                    if self._link_waiting(item, ahead):
                        waiting.add(item["s"])
                        continue
                    lk = self._blocker(item)
                    if lk is None:
                        self._parked.remove(item)
                        self._start(item)
                    else:
                        item["lock"] = lk
                        waiting.add(item["s"])
                if not self._retry_again:
                    break
        finally:
            self._retrying = False
        if not self._parked:
            self._park_timer.stop()

    def _expire_parked(self):
        now = time.monotonic()
        late = [p for p in self._parked if p["deadline"] <= now]
        for item in late:
            self._parked.remove(item)
            lk = item.get("lock") or self._blocker(item)
            self._reply(item["sock"], item["rid"], error=self._busy(lk) if lk else RequestError(
                "busy", tr("The request waited too long")))
        if late:
            self._retry_parked()
        if not self._parked:
            self._park_timer.stop()

    def _forget(self, s):
        """A session ends: its scan, its locks and its waiting requests go."""
        self._parked = [p for p in self._parked if p["s"] is not s]
        if self.periodic_owner is s:
            self._stop_periodic()
        self.arb.release(owner=s)

    def _locks_changed(self):
        self._retry_parked()
        locks = self._lock_list()
        self._broadcast(lambda s: {"event": "locks", "locks": locks})

    def _lock_list(self):
        out = []
        for lk in self.arb.locks.values():
            d = lk.to_dict()
            d["mine"] = False
            d["owner"] = lk.owner.token if isinstance(lk.owner, Session) else ""
            out.append(d)
        return out

    def _guard_notice(self, s, write_addrs, who=None):
        """Writes inside another client's guard: tell both sides and the traffic log; returns the
        warning for the writer's answer (None: no guard was touched)."""
        hits = self.arb.guards(s, write_addrs)
        if not hits:
            return None
        who = who or (s.iface.label(language()) if isinstance(s, Session) else tr("Debug Bridge"))
        texts = []
        for lk, addrs in hits:
            where = ", ".join(hex32(a) for a in addrs[:4]) + (" …" if len(addrs) > 4 else "")
            text = tr("{0} wrote {1} inside {2}, guarded by {3}").format(who, where, lk.what(), lk.label)
            texts.append(text)
            self.host._log.emit("WARN", text)
            if isinstance(lk.owner, Session):
                self._send(lk.owner, {"event": "guard_write", "lock": lk.id, "by": who, "addrs": addrs})
        warning = {"code": "guarded", "message": "; ".join(texts),
                   "locks": [lk.to_dict() for lk, _a in hits]}
        if isinstance(s, Session):
            self._send(s, {"event": "guard_warning", **warning})
        return warning

    def _lock_scope(self, s, req):
        """(mode, ranges, names) of a lock request."""
        scope, mode = req.get("scope"), req.get("mode")
        if not scope:
            if mode not in (None, A.LINK):
                raise RequestError("bad_request", tr("A {0} lock needs a scope").format(mode))
            return A.LINK, [], []
        mode = mode or A.EXCLUSIVE
        if mode not in (A.EXCLUSIVE, A.GUARD):
            raise RequestError("bad_request", tr("A lock with a scope is exclusive or guard"))
        if not isinstance(scope, list):
            scope = [scope]
        ranges, names = [], []
        for ent in scope:
            if isinstance(ent, str):
                ranges.append(self._scope_window(s, ent))
                names.append(ent)
                continue
            if not isinstance(ent, dict):
                raise RequestError("bad_request", "a scope entry is a name or an object")
            if "name" in ent:
                ranges.append(self._scope_window(s, str(ent["name"]), bool(ent.get("tree"))))
                names.append(str(ent["name"]) + ("/*" if ent.get("tree") else ""))
                continue
            size = int(ent.get("size", 4))
            if size <= 0:
                raise RequestError("bad_request", "size must be > 0")
            lo = self._addr(s, ent)
            ranges.append((lo, lo + size))
            names.append(str(ent.get("label") or f"{hex32(lo)}+{size}"))
        return mode, ranges, names

    def _scope_window(self, s, name, tree=False):
        """Address window of an address-map entry: an IP's window, a subsystem's or sequencer's
        own registers (with `tree`: the whole window, its contents too)."""
        if s.group == "project":
            from axil_studio.core import addrmap
            proj = self.host.ctx.project
            inst = next((i for i, _p in proj.walk() if i.name == name), None)
            if inst is not None:
                size = addrmap.window_of(proj, inst)
                if inst.bridge and not tree and inst.self_window:
                    size = inst.self_window
                return inst.base, inst.base + max(4, size)
        ip = self.host.find_ip(s.group, name)
        if ip is None:
            raise RequestError("bad_request", tr("{0} is not in the address map").format(name))
        return ip.base, ip.base + max(4, ip.span)

    def _grant(self, item):
        s = item["s"]
        if not self.host.link.connected:
            self._reply(item["sock"], item["rid"], error=RequestError(
                "not_connected", tr("The Debug Bridge is not connected")))
            return
        try:
            lk = self.arb.acquire(s, item["mode"], item["ranges"], item["names"], item["label"])
        except A.Blocked as exc:            # taken meanwhile: wait again
            item["lock"] = exc.lock
            self._parked.insert(0, item)
            if not self._park_timer.isActive():
                self._park_timer.start()
            return
        if lk.mode == A.LINK:
            self.host._log.emit("INFO", tr("{0} holds the link").format(lk.label))
        self._reply(item["sock"], item["rid"], lk.to_dict())

    # ------------------------------------------------------------ bus access
    def _access(self, s, sock, rid, req, addrs, job, writes=(), quiet=False, ranges=()):
        self._check_link(s)
        self._submit({"kind": "access", "s": s, "sock": sock, "rid": rid, "addrs": list(addrs), "job": job,
                      "writes": list(writes), "quiet": quiet, "ranges": list(ranges)}, req)

    def _run(self, s, sock, rid, job, writes=(), quiet=False, warning=None):
        """Run `job` on the Debug Bridge's request queue. `quiet` silences the
        hexbus traffic log while still updating the Debug Bridge register cache."""
        link = self.host.link

        src = f"{s.iface.label(language())} · {s.ip_name}" if s.ip_name else s.iface.label(language())

        queued = time.monotonic()

        def work():
            link.quiet = quiet
            before = getattr(link, "source", "")
            link.source = src                   # the traffic shows which interface made the access
            link.req_t = queued                 # ... and how long it waited in the queue
            try:
                return job(link)
            finally:
                link.quiet = False
                link.source = before
                link.req_t = None

        def ok(result):
            self._check_periodic()
            rlist = reads_of(result)
            if rlist or writes:
                src = s.iface.label(language())
                if hasattr(self.host, "record_many"):
                    self.host.record_many(rlist, writes, src)
                elif not quiet:
                    for addr, value in rlist:
                        self.host.record(addr, value, src)
            self._reply(sock, rid, result if not isinstance(result, tuple) else result[0], warning=warning)

        def reads_of(result):
            return result[1] if isinstance(result, tuple) else []

        def fail(exc):
            self._check_periodic()
            self._reply(sock, rid, error=RequestError("bus", str(exc)))
        self.host.bus.run(work, ok, fail)

    def _op_read(self, s, sock, rid, req):
        addr = self._addr(s, req)
        self._access(s, sock, rid, req, [addr], lambda link: (lambda v: (v, [(addr, v)]))(link.read(addr)),
                     quiet=bool(req.get("quiet")))

    def _op_write(self, s, sock, rid, req):
        addr, value = self._addr(s, req), int(req["value"]) & 0xFFFFFFFF
        self._access(s, sock, rid, req, [addr], lambda link: link.write(addr, value),
                     writes=[(addr, value)], quiet=bool(req.get("quiet")))

    def _op_batch(self, s, sock, rid, req):
        ops = req["ops"]
        if not isinstance(ops, list):
            raise RequestError("bad_request", "ops must be a list")
        steps = []
        for st in ops:
            if not isinstance(st, dict):
                raise RequestError("bad_request", "batch step must be an object")
            kind = st.get("op")
            if kind not in ("read", "write"):
                raise RequestError("bad_request", f"batch step '{kind}'")
            steps.append((kind, self._addr(s, st), int(st.get("value", 0)) & 0xFFFFFFFF))

        writes = [(addr, value) for kind, addr, value in steps if kind == "write"]
        self._access(s, sock, rid, req, [addr for _k, addr, _v in steps], lambda link: run_batch(link, steps),
                     writes=writes, quiet=bool(req.get("quiet")))

    def _op_read_until(self, s, sock, rid, req):
        """Read one address up to `max` times; stop after the first word with (word & mask) == value."""
        addr = self._addr(s, req)
        n = max(1, min(MAX_UNTIL, int(req.get("max", 1))))
        mask, want = int(req.get("mask", 0)), int(req.get("value", 0))

        def job(link):
            out = []
            for _ in range(n):
                v = link.read(addr)
                out.append(v)
                if mask and v & mask == want:
                    break
            return out, [(addr, out[-1])] if out else []
        self._access(s, sock, rid, req, [addr], job, quiet=bool(req.get("quiet", True)))

    def _op_read_burst(self, s, sock, rid, req):
        """`count` words from one hexbus burst (A<addr>R<count>): consecutive addresses
        (`inc`, default) or the same address (a FIFO). Quiet by default: the values are not
        recorded in the Debug Bridge views."""
        addr = self._addr(s, req) & 0xFFFFFFFC
        n = int(req.get("count", 1))
        if not 1 <= n <= MAX_BURST:
            raise RequestError("bad_request", f"count must be 1..{MAX_BURST}")
        inc = bool(req.get("inc", True))
        quiet = bool(req.get("quiet", True))

        def job(link):
            if hasattr(link, "read_burst"):
                vals = list(link.read_burst(addr, n, inc=inc))
            else:
                vals = [link.read((addr + 4 * i) & 0xFFFFFFFF if inc else addr) for i in range(n)]
            reads = [] if quiet else [((addr + 4 * i) & 0xFFFFFFFF if inc else addr, v) for i, v in enumerate(vals)]
            return vals, reads
        self._access(s, sock, rid, req, [addr], job, quiet=quiet,
                     ranges=[(addr, addr + 4 * n)] if inc else ())

    def _op_periodic_start(self, s, sock, rid, req):
        """The FPGA reads `addrs` (1..16) every `period` clock cycles by itself (hbauto) and the
        values come back as "periodic" events. Needs the lock; any other access of the link
        stops the scan (a "periodic_stopped" event tells the interface)."""
        self._check_link(s)
        if not self.arb.holds_link(s):
            raise RequestError("bad_request", tr("Take the lock before starting a periodic scan"))
        link = self.host.link
        if not hasattr(link, "start_periodic"):
            raise RequestError("unsupported", tr("This link has no periodic scan"))
        items = req["addrs"]
        if not isinstance(items, list) or not 1 <= len(items) <= MAX_SCAN:
            raise RequestError("bad_request", f"addrs must be a list of 1..{MAX_SCAN} entries")
        addrs = [(int(a) & 0xFFFFFFFF) if not isinstance(a, dict) else self._addr(s, a) for a in items]
        period = int(req["period"])
        if not 2 <= period <= 0xFFFFFFFF:
            raise RequestError("bad_request", "period must be 2..0xFFFFFFFF clock cycles")
        with self._plock:
            self._pbuf = []
        self.periodic_owner = s

        def sample(addr, value):
            self._periodic_in([addr & 0xFFFFFFFC, value & 0xFFFFFFFF])

        def error():
            self._periodic_in("error")

        def job(link):
            link.start_periodic(addrs, period, sample_cb=sample, error_cb=error)
            return None
        self._run(s, sock, rid, job, quiet=bool(req.get("quiet", True)))

    def _op_periodic_stop(self, s, sock, rid, req):
        if self.periodic_owner is not s:
            self._reply(sock, rid, None)
            return
        self.periodic_owner = None

        def job(link):
            if hasattr(link, "stop_periodic"):
                link.stop_periodic()
            return None
        self._run(s, sock, rid, job, quiet=True)

    def _periodic_in(self, item):
        """Reader thread: keep the sample; the GUI thread sends them in one event."""
        with self._plock:
            first = not self._pbuf
            self._pbuf.append(item)
        if first:
            try:
                self._periodic_ready.emit()
            except RuntimeError:
                pass

    def _flush_periodic(self):
        with self._plock:
            items, self._pbuf = self._pbuf, []
        s = self.periodic_owner
        if s is None or not items:
            return
        samples = [it for it in items if it != "error"]
        if samples:
            self._send(s, {"event": "periodic", "samples": samples})
        if len(samples) != len(items):
            self._send(s, {"event": "periodic_error"})

    def _check_periodic(self):
        """A link access stopped the FPGA scan: tell the interface that started it."""
        s = self.periodic_owner
        if s is not None and not getattr(self.host.link, "periodic_active", False):
            self._flush_periodic()
            self.periodic_owner = None
            self._send(s, {"event": "periodic_stopped"})

    def _stop_periodic(self):
        self.periodic_owner = None
        link = self.host.link
        if getattr(link, "periodic_active", False) and hasattr(link, "stop_periodic"):
            self.host.bus.run(link.stop_periodic, None, None)

    def _op_lock(self, s, sock, rid, req):
        """Hold the whole link (no scope), or address windows: `scope` [name | {"name", "tree"} |
        {"addr"|"offset", "size"}], `mode` "exclusive" (default) or "guard". Waits up to `wait` ms
        for a conflicting lock to go. Result: the lock (its id for unlock)."""
        self._check_link(s)
        mode, ranges, names = self._lock_scope(s, req)
        label = str(req.get("label") or s.iface.label(language()))
        self._submit({"kind": "lock", "s": s, "sock": sock, "rid": rid, "mode": mode, "ranges": ranges,
                      "names": names, "label": label}, req)

    def _op_unlock(self, s, sock, rid, req):
        """Release one lock (`lock`: its id) or all of this session's locks."""
        lid = req.get("lock")
        if self.periodic_owner is s:
            gone = [lk for lk in self.arb.held_by(s) if lid is None or lk.id == int(lid)]
            if any(lk.mode == A.LINK for lk in gone):
                self._stop_periodic()
        self.arb.release(None if lid is None else int(lid), owner=s)
        self._reply(sock, rid, None)

    def _op_locks(self, s, sock, rid, req):
        out = self._lock_list()
        for d in out:
            d["mine"] = d["owner"] == s.token
        self._reply(sock, rid, out)

    def _unlock(self):
        """Every lock goes (the board was disconnected)."""
        if self.periodic_owner is not None:
            self._stop_periodic()
        owners = {}
        for lk in self.arb.locks.values():
            if isinstance(lk.owner, Session):
                owners.setdefault(lk.owner, []).append(lk.id)
        self.arb.clear()
        for owner, ids in owners.items():
            self._send(owner, {"event": "locks_lost", "locks": ids, "reason": "disconnected"})

    def force_release(self, lock_ids=None):
        """The user takes locks away from their owners (an interface hangs on the link): the owners
        get "locks_lost" (reason "forced"); a scan of a link lock stops. Returns the locks taken."""
        gone = [lk for lk in self.arb.locks.values() if lock_ids is None or lk.id in lock_ids]
        if not gone:
            return []
        for lk in gone:
            if lk.mode == A.LINK and self.periodic_owner is lk.owner:
                self._stop_periodic()
        owners = {}
        for lk in gone:
            owners.setdefault(lk.owner, []).append(lk.id)
            self.host._log.emit("WARN", tr("Lock taken away by the user: {0}").format(lk.describe()))
        for lk in gone:
            self.arb.release(lk.id)
        for owner, ids in owners.items():
            if isinstance(owner, Session):
                self._send(owner, {"event": "locks_lost", "locks": ids, "reason": "forced"})
        return gone

    def _op_ip(self, s, sock, rid, req):
        self._reply(sock, rid, self.ip_info(s))

    def _settings(self, s, name=None):
        d = (self.host.ctx.project.debug or {}).get("interfaces", {})
        return dict(d.get(name or s.ip_name, {}))

    def _peer_ips(self, s):
        """The other IPs of the same group that use the same interface."""
        if s.group == "project":
            ips = self.host.ctx.address_ips()
        else:
            ips = [ip for ip in (self.host.find_ip(s.group, n) for n in self._group_names(s.group)) if ip]
        return [ip for ip in ips if ip.name != s.ip_name and ip.panel == s.iface.id]

    def _group_names(self, group):
        return [ip.name for ip in self.host._extra()] if group == "extra" else []

    def _sequencer_names(self, s):
        """Names of cmd_seq (PCS) instances in the project (interfaces may load programs into them)."""
        if s.group != "project":
            return []
        proj = getattr(getattr(self.host, "ctx", None), "project", None)
        if proj is None or not hasattr(proj, "walk"):
            return []
        return [inst.name for inst, _parent in proj.walk() if getattr(inst, "sequencer", False)]

    def _target(self, s, req):
        """The instance a settings request is for: this IP, one of its peers, or a project cmd_seq."""
        name = req.get("ip") or s.ip_name
        if name != s.ip_name and name not in [p.name for p in self._peer_ips(s)] and name not in self._sequencer_names(s):
            raise RequestError("bad_request", tr("{0} is not an IP with the same interface").format(name))
        return name

    def _op_peers(self, s, sock, rid, req):
        out = []
        for ip in self._peer_ips(s):
            d = ip.to_dict()
            d.pop("regspec", None)
            d["base"] = ip.base
            d["settings"] = self._settings(s, ip.name)
            out.append(d)
        self._reply(sock, rid, out)

    def _op_address_map(self, s, sock, rid, req):
        """Every entry of the address map (project IPs) with its base, window and register map:
        what an interface needs to resolve names (e.g. the cmd_seq assembler)."""
        out = []
        if s.group == "project":
            from axil_studio.core import addrmap
            proj = self.host.ctx.project
            for inst, parent in proj.walk():
                d = proj.definition_of(inst)
                kind = ("cmd_seq" if inst.sequencer else "subsystem" if inst.bridge
                        else "external" if inst.external else "ip")
                out.append({"name": inst.name, "kind": kind, "ip": d.name if d else "",
                            "base": inst.base, "window": addrmap.window_of(proj, inst),
                            "parent": parent.name if parent is not None else "",
                            "registers": [r.to_dict() for r in d.registers] if d else []})
        else:
            for ip in [self._ip(s)] + self._peer_ips(s):
                out.append({"name": ip.name, "kind": "ip", "ip": ip.ref or ip.name, "base": ip.base,
                            "window": ip.span, "parent": "", "registers": [r.to_dict() for r in ip.registers]})
        self._reply(sock, rid, out)

    def _op_settings_get(self, s, sock, rid, req):
        self._reply(sock, rid, self._settings(s, self._target(s, req)))

    def _op_settings_set(self, s, sock, rid, req):
        values = req["values"]
        if not isinstance(values, dict):
            raise RequestError("bad_request", "values must be an object")
        name = self._target(s, req)
        cur = self._settings(s, name)
        changed = any(cur.get(k) != v for k, v in values.items())
        if changed:
            cur.update(values)
            for k in [k for k, v in values.items() if v is None]:
                cur.pop(k, None)              # None removes a value
            dbg = dict(self.host.ctx.project.debug or {})
            ifs = dict(dbg.get("interfaces", {}))
            ifs[name] = cur
            dbg["interfaces"] = ifs
            self.host.ctx.project.debug = dbg
            self.host.ctx.mark_modified("interface")
        # Notify open sessions for `name` (e.g., an open cmd_seq window reloads a newly uploaded .s)
        for other in list(self.sessions.values()):
            if other is not s and other.ip_name == name and other.socket is not None:
                try:
                    self._send(other, {"event": "settings", "settings": dict(cur)})
                except RequestError:
                    pass
        self._reply(sock, rid, None)

    def _op_show_register(self, s, sock, rid, req):
        self._ip(s)
        self.host.show_register(s.group, s.ip_name, req.get("register"))
        self._reply(sock, rid, None)

    def _op_add_config(self, s, sock, rid, req):
        ip = self._ip(s)
        rows = []
        for r in req["rows"]:
            if ip.get_register(str(r["register"])) is None:
                raise RequestError("bad_request", tr("{0} has no register {1}").format(ip.name, r["register"]))
            rows.append((s.group, ip.name, str(r["register"]), int(r["value"])))
        self.host.add_config_rows(rows)
        self._reply(sock, rid, None)

    def _op_status(self, s, sock, rid, req):
        self.host.status(f"{s.iface.label(language())}: {req.get('text', '')}")
        self._reply(sock, rid, None)

    def _op_log(self, s, sock, rid, req):
        self.host._log.emit("INFO", f"{s.iface.label(language())}: {req.get('text', '')}")
        self._reply(sock, rid, None)

    # ------------------------------------------------------------ events
    def _broadcast(self, make):
        for s in list(self.sessions.values()):
            if s.socket is not None:
                try:
                    self._send(s, make(s))
                except RequestError:
                    pass

    def _on_connection(self, on):
        if not on:
            if self.arb.locks:
                self._unlock()
            for item in list(self._parked):
                self._parked.remove(item)
                self._reply(item["sock"], item["rid"], error=RequestError(
                    "not_connected", tr("The Debug Bridge is not connected")))
        self._broadcast(lambda s: {"event": "connection", "connected": bool(on), "port": self.host.port_name()})

    def _on_project(self, _source=None):
        def ev(s):
            try:
                return {"event": "ip", "ip": self.ip_info(s)}
            except RequestError:
                return {"event": "ip_removed"}
        self._broadcast(ev)

    def _on_theme(self):
        self._broadcast(lambda s: {"event": "theme", "theme": theme_info()})


def describe(iface, lang):
    """One line about an interface for tooltips and lists."""
    return f"{iface.label(lang)} {iface.version}".strip() + f" · {iface.folder}"


# ---------------------------------------------------------------- settings dialog
def folders_dialog(parent, ctx):
    """Edit the IP interface folders and see which interfaces are found."""
    from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QFileDialog, QHBoxLayout, QListWidget, QTreeWidget,
                                   QTreeWidgetItem, QVBoxLayout)
    from axil_studio import ui
    dlg = QDialog(parent)
    dlg.setWindowTitle(tr("IP interface folders"))
    dlg.resize(760, 520)
    lay = QVBoxLayout(dlg)
    lay.addWidget(ui.note(tr("AXIL Studio looks for IP interfaces (folders with an axil-interface.json) in these folders "
                             "first, then next to the open IP libraries, then in its own interfaces folder.")))
    lst = QListWidget()
    for f in settings_folders():
        lst.addItem(f)
    lay.addWidget(lst)
    row = QHBoxLayout()
    found = QTreeWidget()
    found.setHeaderLabels([tr("Interface"), "Id", tr("Version"), tr("Where")])
    found.setRootIsDecorated(False)

    def folders():
        return [lst.item(i).text() for i in range(lst.count())]

    def refresh():
        found.clear()
        libs = [lib.path for lib in getattr(ctx, "libraries", []) if getattr(lib, "path", None)]
        its, errors = interfaces.discover(folders(), libs)
        where = {"settings": tr("settings folder"), "library": tr("library folder"), "builtin": "AXIL Studio"}
        for it in sorted(its.values(), key=lambda x: x.label(language()).lower()):
            item = QTreeWidgetItem([it.label(language()), it.id, it.version, f"{where.get(it.source, it.source)} · {it.folder}"])
            item.setToolTip(3, it.folder + ("\n" + tr("Also found (not used): {0}").format(", ".join(it.shadowed))
                                            if it.shadowed else ""))
            found.addTopLevelItem(item)
        for e in errors:
            item = QTreeWidgetItem([tr("Error"), "", "", e])
            found.addTopLevelItem(item)
        for c in range(4):
            found.resizeColumnToContents(c)

    def add():
        d = QFileDialog.getExistingDirectory(dlg, tr("IP interface folder"))
        if d and d not in folders():
            lst.addItem(d)
            refresh()

    def remove():
        for it in lst.selectedItems():
            lst.takeItem(lst.row(it))
        refresh()
    row.addWidget(ui.button(tr("Add folder…"), "plus", "ghost", add))
    row.addWidget(ui.button(tr("Remove"), None, "ghost", remove))
    row.addStretch(1)
    lay.addLayout(row)
    lay.addWidget(ui.label(tr("Interfaces found"), "section"))
    lay.addWidget(found, 1)
    bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
    bb.accepted.connect(dlg.accept)
    bb.rejected.connect(dlg.reject)
    lay.addWidget(bb)
    refresh()
    if dlg.exec() == QDialog.DialogCode.Accepted:
        set_settings_folders(folders())
        return True
    return False


def ip_tooltip_line(ctx, panel_id):
    """Tooltip line for an IP that names an interface ("" when none)."""
    if not panel_id:
        return ""
    its, _ = discover(ctx)
    it = its.get(panel_id)
    if it is None:
        return "\n" + tr("IP interface: {0} (not found)").format(panel_id)
    return "\n" + tr("IP interface: {0} (UART-to-AXI Debug Bridge)").format(it.label(language()))


__all__ = ["InterfaceService", "folders_dialog", "discover", "settings_folders", "set_settings_folders",
           "ip_tooltip_line", "describe", "hex32"]
