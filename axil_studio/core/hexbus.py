"""
Hexbus host link for the ZipCPU hexbus AXI4-Lite debug bridge (with hbauto).

Protocol (as implemented in hdl/v2005/hexbus):
  Host -> FPGA : 'A'<hex addr>  set address (bit0 = 1 -> no auto-increment)
                 'W'<hex data>  write 32-bit word
                 'R'            read 32-bit word
                 'R'<hex count> burst read of <count> words (uses current inc)
                 'S0'           stop burst/periodic scan and clear scan list
                 'S1'           append last 'A' address to scan list (max 16)
                 'S'<hex clks>  start periodic scan every <clks> clock cycles (>=2)
                 'T'            reset the bridge
                 A command is executed when the next non-hex character
                 arrives, so every request is terminated with '\n'.
  FPGA -> Host : 'A'+8 hex  address set     'K'+8 hex  write acknowledged
                 'R'+8 hex  read data       'E'        bus error
                 'T'        reset           'I'        interrupt
                 'Z'        idle            CR/LF      separators
"""

import queue
import threading
import time
from axil_studio.i18n import tr

try:
    import serial
    import serial.tools.list_ports
    SERIAL_IMPORT_ERROR = None
except ImportError as _exc:  # pragma: no cover
    serial = None
    SERIAL_IMPORT_ERROR = str(_exc)

SIM_PORT = "SIMULATOR"
MAX_SCAN = 16
_HEX = "0123456789abcdef"
_WORD_TOKENS = "RKAS"      # followed by up to 8 hex digits
_SINGLE_TOKENS = "TEIZ"    # stand-alone characters


class HexbusError(Exception):
    pass


def list_ports():
    ports = [SIM_PORT]
    if serial is not None:
        ports = [p.device for p in serial.tools.list_ports.comports()] + ports
    return ports


class HexbusLink:
    """Thread-safe request/response link to the hexbus bridge."""

    def __init__(self, log_cb=None, interrupt_cb=None, timeout=1.0, txn_cb=None):
        self.log_cb = log_cb or (lambda direction, text: None)
        # one call per bus transaction (dict, see _txn), on the thread that made it
        self.txn_cb = txn_cb
        self.source = ""        # who makes the current transactions (set by the caller around a job)
        # time.monotonic() at which the caller queued the current job (set around a job, like
        # `source`): the first transaction of the job reports the wait as its queue time
        self.req_t = None
        self._t_tx = None       # ... when the last command went out on the port
        self._tx_n = self._rx_n0 = 0
        self.tx_bytes = self.rx_bytes = 0
        self.last_rx = None     # time.monotonic() of the last byte from the board
        self.last_ok = None     # ... of the last complete answer
        self.last_rtt = None    # s, request -> last token of the last transaction
        self.last_fail = None   # ... of the last transaction that got no answer
        self.interrupt_cb = interrupt_cb or (lambda: None)
        self.timeout = timeout
        self.ser = None
        self._lock = threading.RLock()
        self._rx = queue.Queue()
        self._stream_q = queue.Queue()
        self._reader = None
        self._running = False
        self._tok = None
        self._digits = ""
        self._rx_line = ""
        self._cur_addr = None   # address currently loaded in the bridge
        self.quiet = False      # suppress traffic logging (e.g. background polling)
        self._line_quiet = False
        self._periodic_active = False
        self._periodic_cb = None
        self._periodic_err_cb = None
        self._periodic_addr = 0
        self.scan = None
        # hbauto in the bridge: None = not known yet, True / False after the first burst.
        # A bridge built before hbauto answers `R<count>` with one word and ignores `S`.
        self.hbauto = None
        self.probe_s = 0.25     # wait for the 2nd burst word before calling the bridge old

    # ------------------------------------------------------------ connection
    @property
    def connected(self):
        """False once the port is closed or the reader stopped (port removed ...)."""
        return self.ser is not None and self._running

    @property
    def periodic_active(self):
        """True while the FPGA is autonomously streaming periodic reads."""
        return self._periodic_active

    def _reset_rx(self):
        self._tok = None
        self._digits = ""
        self._rx_line = ""
        self._line_quiet = False
        self._periodic_active = False
        self._periodic_cb = None
        self._periodic_err_cb = None
        self._periodic_addr = 0
        for q in (self._rx, self._stream_q):
            while not q.empty():
                try:
                    q.get_nowait()
                except queue.Empty:
                    break

    def open(self, port, baud):
        self.close()
        self._cur_addr = None
        self.hbauto = None
        self._reset_rx()
        self._reset_stats()
        if port == SIM_PORT:
            self.ser = SimulatedHexbus()
        else:
            if serial is None:
                raise HexbusError("pyserial is not installed (pip install pyserial)")
            self.ser = serial.Serial(port, baud, bytesize=8, parity="N",
                                     stopbits=1, timeout=0.05)
        self._start_reader()

    def attach(self, ser):
        """Use an already opened pyserial-like object (e.g. a simulator)."""
        self.close()
        self._cur_addr = None
        self.hbauto = None
        self._reset_rx()
        self._reset_stats()
        self.ser = ser
        self._start_reader()

    def _reset_stats(self):
        self.tx_bytes = self.rx_bytes = 0
        self.last_rx = self.last_ok = self.last_rtt = self.last_fail = None

    def _txn(self, op, addr, data=None, n=1, t0=None, err=None):
        """Report one bus transaction: op R / W / RB (burst read) / WB (pipelined writes) /
        P (periodic scan start) / T (bridge ping).

        t0: when the transaction was asked for (before waiting for the link). Measured:
        queue = asked (or queued by the caller, `req_t`) -> command written to the port,
        rtt = written -> answer complete, tx_n / rx_n = bytes sent / received meanwhile."""
        now = time.monotonic()
        q0, self.req_t = (self.req_t if self.req_t is not None else t0), None
        t_tx = self._t_tx if t0 is not None else None
        self._t_tx = None
        cb = self.txn_cb
        if cb is None:
            return
        rec = {"time": time.time(), "src": self.source, "op": op, "addr": addr, "data": data, "n": n,
               "rtt": None if t0 is None or err else now - (t_tx if t_tx is not None else t0), "err": err,
               "quiet": self.quiet}
        if t_tx is not None:
            rec["queue"] = max(0.0, t_tx - q0) if q0 is not None else None
            rec["tx_n"], rec["rx_n"] = self._tx_n, max(0, self.rx_bytes - self._rx_n0)
        try:
            cb(rec)
        except Exception:  # noqa: BLE001  (a display bug must not break the bus)
            pass

    def ping(self):
        """Is the bridge answering? `T` (bridge reset: no AXI access, the address register is
        reloaded on the next access). Returns the round trip in s."""
        t0 = time.monotonic()
        with self._lock:
            self._cur_addr = None
            try:
                tokens = self._transact("T\n", 1)
            except HexbusError as exc:
                self._txn("T", None, t0=t0, err=str(exc))
                raise
            if tokens[0][0] != "T":
                raise HexbusError(tr("Unexpected reset response {0}").format(tokens[0]))
            t_tx = self._t_tx or t0
            self._txn("T", None, t0=t0)
            return time.monotonic() - t_tx

    def _start_reader(self):
        self._running = True
        self._reader = threading.Thread(target=self._reader_loop, daemon=True)
        self._reader.start()

    def close(self):
        if self._periodic_active and self.ser is not None:
            self._periodic_active = False
            try:
                self.ser.write(b"S0\n")
            except Exception:
                pass
        self._running = False
        if self._reader is not None:
            self._reader.join(timeout=0.5)
            self._reader = None
        with self._lock:
            self._cur_addr = None
            self._periodic_active = False
            self._periodic_cb = None
            self._periodic_err_cb = None
            if self.ser is not None:
                try:
                    self.ser.close()
                finally:
                    self.ser = None

    # ------------------------------------------------------------ receive path
    def _reader_loop(self):
        while self._running and self.ser is not None:
            try:
                data = self.ser.read(256)
            except Exception as exc:  # port removed, etc.
                self._running = False           # `connected` is False before anyone hears about it
                self._periodic_active = False
                self.log_cb("ERR", tr("Serial read failed: {0}").format(exc))
                break
            if data:
                self.rx_bytes += len(data)
                self.last_rx = time.monotonic()
            for b in data:
                self._feed(chr(b & 0x7F))

    def _feed(self, c):
        if c in "\r\n":
            self._finish()
            if self._rx_line and not self._line_quiet:
                self.log_cb("RX", self._rx_line)
            self._rx_line = ""
            return
        if not self._rx_line:
            self._line_quiet = self.quiet   # quiet state when the line started
        self._rx_line += c
        if c in _WORD_TOKENS:
            self._finish()
            self._tok, self._digits = c, ""
        elif c in _SINGLE_TOKENS:
            self._finish()
            self._emit(c, None)
            if c == "Z":  # idle characters arrive without line breaks
                self._rx_line = self._rx_line[:-1]
        elif c in _HEX and self._tok is not None:
            self._digits += c
            if len(self._digits) == 8:
                self._finish()
        else:
            self._finish()

    def _finish(self):
        if self._tok is not None:
            value = int(self._digits, 16) if self._digits else 0
            self._emit(self._tok, value)
            self._tok, self._digits = None, ""

    def _emit(self, tok, value):
        if tok == "Z":
            self.log_cb("IDLE", "Z")
            return
        if tok == "I":
            self.interrupt_cb()
            return
        if self._periodic_active:
            if tok == "A":
                self._periodic_addr = value & 0xFFFFFFFC
                return
            if tok == "R":
                cb = self._periodic_cb
                if cb is not None:
                    cb(self._periodic_addr, value)
                else:
                    self._stream_q.put((self._periodic_addr, value))
                return
            if tok == "E":
                self._periodic_active = False
                err_cb = self._periodic_err_cb
                if err_cb is not None:
                    err_cb()
                else:
                    self.log_cb("ERR", tr("AXI bus error during periodic scan"))
                return
        self._rx.put((tok, value))

    def _stop_periodic_locked(self, drain_s=0.025):
        """Stop FPGA periodic streaming and drain any in-flight responses.
        Caller must hold `self._lock`."""
        if not self._periodic_active:
            return
        self._periodic_active = False
        self._periodic_cb = None
        self._periodic_err_cb = None
        self._cur_addr = None
        if self.ser is not None and self._running:
            if not self.quiet:
                self.log_cb("TX", "S0")
            try:
                self.ser.write(b"S0\n")
            except Exception as exc:
                self._running = False
                raise HexbusError(tr("Serial write failed: {0}").format(exc)) from exc
            # Drain any in-flight periodic tokens until the RX stream goes quiet.
            hard_end = time.monotonic() + max(0.15, drain_s * 6)
            while time.monotonic() < hard_end:
                rem = min(drain_s, hard_end - time.monotonic())
                if rem <= 0:
                    break
                try:
                    self._rx.get(timeout=rem)
                except queue.Empty:
                    break

    # ------------------------------------------------------------ transactions
    def _transact(self, text, count, what=None, log_text=None,
                  drain_on_error=False, per_token_timeout=False):
        label = text.strip() if log_text is None else log_text
        with self._lock:
            if self.ser is None:
                raise HexbusError(tr("Not connected"))
            if not self._running:
                raise HexbusError(tr("Connection lost (serial port read failed); reconnect"))
            self._stop_periodic_locked()
            while not self._rx.empty():
                self._rx.get_nowait()
            if not self.quiet:
                self.log_cb("TX", label)
            self._t_tx = None
            self._rx_n0 = self.rx_bytes
            t0 = time.monotonic()
            try:
                self.ser.write(text.encode("ascii"))
                self.tx_bytes += len(text)
                self._t_tx, self._tx_n = time.monotonic(), len(text)
            except Exception as exc:
                self._running = False
                raise HexbusError(tr("Serial write failed: {0}").format(exc)) from exc
            tokens = []
            deadline = time.monotonic() + self.timeout
            while len(tokens) < count:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    self.last_fail = time.monotonic()
                    raise HexbusError(tr("Timeout waiting for the response to '{0}'").format(label))
                try:
                    tok = self._rx.get(timeout=remaining)
                except queue.Empty:
                    continue
                if per_token_timeout:
                    deadline = time.monotonic() + self.timeout
                tokens.append(tok)
                if tok[0] == "E":
                    if drain_on_error:
                        while len(tokens) < count:
                            rem = min(0.05, deadline - time.monotonic())
                            if rem <= 0:
                                break
                            try:
                                tokens.append(self._rx.get(timeout=rem))
                            except queue.Empty:
                                break
                    self.last_ok = time.monotonic()     # the bridge answered (with an AXI error)
                    if what:
                        raise HexbusError(tr("AXI bus error (SLVERR / DECERR) on {0}").format(what))
                    raise HexbusError(tr("AXI bus error on '{0}'").format(label))
            self.last_ok = time.monotonic()
            self.last_rtt = self.last_ok - t0
            return tokens

    def reset(self):
        with self._lock:
            self._cur_addr = None
            tokens = self._transact("T\n", 1)
            if tokens[0][0] != "T":
                raise HexbusError(tr("Unexpected reset response {0}").format(tokens[0]))

    def _access(self, addr, cmd, expect):
        """Run one bus access. The address (no auto-increment) is only sent
        when it differs from the one already loaded in the bridge."""
        target = (addr & 0xFFFFFFFC) | 1
        op = "R" if cmd == "R" else "W"
        wval = None if cmd == "R" else int(cmd[1:], 16)
        t0 = time.monotonic()           # asked: the wait for the link counts as queue time
        with self._lock:
            self._stop_periodic_locked()
            prefix = "" if self._cur_addr == target else f"A{target:x}"
            try:
                what = (tr("read of 0x{0:08X}") if cmd == "R" else tr("write of 0x{0:08X}")).format(addr & 0xFFFFFFFC)
                tokens = self._transact(prefix + cmd + "\n", 2 if prefix else 1, what)
            except HexbusError as exc:
                self._cur_addr = None
                self._txn(op, addr & 0xFFFFFFFC, wval, t0=t0, err=str(exc))
                raise
            if (prefix and tokens[0][0] != "A") or tokens[-1][0] != expect:
                self._cur_addr = None
                self._txn(op, addr & 0xFFFFFFFC, wval, t0=t0, err="bad response")
                raise HexbusError(tr("Unexpected response {0}").format(tokens))
            self._cur_addr = target
            self._txn(op, addr & 0xFFFFFFFC, tokens[-1][1] if op == "R" else wval, t0=t0)
            return tokens[-1][1]

    def write(self, addr, value):
        self._access(addr, f"W{value & 0xFFFFFFFF:x}", "K")

    def write_many(self, addr, values, window=32):
        """Write multiple 32-bit words to the same address using pipelined
        fixed-width hexbus writes (`W%08x\\n`, 10 bytes each) and verifying every
        `K` write acknowledgement.

        Fixed 8-digit zero-padded hex guarantees each incoming write (10 bytes)
        is much longer than the bridge's `K\\r\\n` reply (3 bytes), so the bridge
        TX UART drains well before the next command arrives even without a TX
        FIFO. When the bridge address changes, the first word is written with
        `write()` to drain the 11-byte `Axxxxxxxx\\r\\n` echo before pipelining.
        """
        vals = [int(v) & 0xFFFFFFFF for v in values]
        if not vals:
            return
        if len(vals) == 1:
            self.write(addr, vals[0])
            return
        aligned = addr & 0xFFFFFFFC
        target = aligned | 1
        what = tr("write of 0x{0:08X}").format(aligned)
        step = max(1, int(window))
        with self._lock:
            self._stop_periodic_locked()
            if self._cur_addr != target:
                self.write(addr, vals[0])
                start = 1
            else:
                start = 0
            for i in range(start, len(vals), step):
                chunk = vals[i:i + step]
                payload = "".join(f"W{v:08x}\n" for v in chunk)
                label = f"W x{len(chunk)} @ 0x{aligned:08X}"
                t0 = time.monotonic()
                try:
                    tokens = self._transact(
                        payload, len(chunk), what,
                        log_text=label, drain_on_error=True,
                    )
                except HexbusError as exc:
                    self._cur_addr = None
                    self._txn("WB", aligned, chunk, len(chunk), t0, str(exc))
                    raise
                if any(tok[0] != "K" for tok in tokens):
                    self._cur_addr = None
                    self._txn("WB", aligned, chunk, len(chunk), t0, "bad response")
                    raise HexbusError(tr("Unexpected response {0}").format(tokens))
                self._txn("WB", aligned, chunk, len(chunk), t0)

    def read(self, addr):
        return self._access(addr, "R", "R")

    def read_burst(self, addr, count, inc=True):
        """Read `count` 32-bit words starting at `addr` with a single hexbus
        burst command (`A<addr>R<count>\\n`).

        When `inc=True` (default), the FPGA auto-increments the address by +4
        after each beat (e.g., reading 256 words of cmd_seq D-mem in one shot).
        When `inc=False`, the same address is read `count` times (e.g., a FIFO).

        The first burst of a connection probes the bridge (`self.hbauto`); a bridge
        without hbauto is then read one word at a time, so the result is the same.
        """
        n = int(count)
        if n <= 0:
            return []
        if n == 1:
            return [self.read(addr)]
        if n > 0xFFFFFF:
            raise ValueError("burst count must be <= 0xFFFFFF")
        aligned = addr & 0xFFFFFFFC
        with self._lock:
            if self.hbauto is None:
                head = self._probe_burst(aligned, inc)
                rest = n - len(head)
                nxt = (aligned + 4 * len(head)) & 0xFFFFFFFF if inc else aligned
                if rest <= 0:
                    return head[:n]
                return head + (self.read_burst(nxt, rest, inc) if rest > 1 else [self.read(nxt)])
            if not self.hbauto:
                return [self.read((aligned + 4 * i) & 0xFFFFFFFF if inc else aligned) for i in range(n)]
            return self._burst(aligned, n, inc)

    def _burst(self, aligned, n, inc, probe=False):
        target = aligned if inc else (aligned | 1)
        what = tr("read of 0x{0:08X}").format(aligned)
        self._stop_periodic_locked()
        need_addr = inc or (self._cur_addr != target)
        prefix = f"A{target:x}" if need_addr else ""
        cmd = f"{prefix}R{n:x}\n"
        label = f"{prefix}R{n:x}"
        expected = n + (1 if need_addr else 0)
        t0 = time.monotonic()
        try:
            # probe: wait for the address and the first word; the second one decides
            tokens = self._transact(
                cmd, expected - 1 if probe else expected, what,
                log_text=label, drain_on_error=True, per_token_timeout=True,
            )
            if probe:
                try:
                    tokens.append(self._rx.get(timeout=self.probe_s))
                except queue.Empty:
                    tokens.append(None)
        except HexbusError as exc:
            self._cur_addr = None
            self._txn("RB", aligned, None, n, t0, str(exc))
            raise
        if probe and tokens[-1] is None:
            tokens.pop()
        data_tokens = tokens[1:] if need_addr else tokens
        if (need_addr and tokens[0][0] != "A") or any(t[0] != "R" for t in data_tokens):
            self._cur_addr = None
            self._txn("RB", aligned, None, n, t0, "bad response")
            raise HexbusError(tr("Unexpected response {0}").format(tokens))
        self._cur_addr = None if inc else target
        vals = [t[1] for t in data_tokens]
        self._txn("RB", aligned, vals, len(vals), t0)
        return vals

    def _probe_burst(self, aligned, inc):
        """Read 2 words with `R2`: hbauto answers both, an older bridge only the first
        (it takes the count as the data of a single read). Sets `self.hbauto`."""
        vals = self._burst(aligned, 2, inc, probe=True)
        self.hbauto = len(vals) == 2
        if not self.hbauto:
            self._cur_addr = None      # the old bridge moved its address on its own
            if not self.quiet:
                self.log_cb("RX", "hexbus: no hbauto in the bridge (burst read word by word, no periodic scan)")
        return vals

    def read_range(self, start_addr, end_addr):
        """Auto-incrementing burst read from `start_addr` through `end_addr`
        (both inclusive, 32-bit word aligned)."""
        start = int(start_addr) & 0xFFFFFFFC
        end = int(end_addr) & 0xFFFFFFFC
        if end < start:
            raise ValueError("end_addr must be >= start_addr")
        count = ((end - start) >> 2) + 1
        return self.read_burst(start, count, inc=True)

    # ------------------------------------------------------------ periodic scan
    def start_periodic(self, addrs, period_clks, sample_cb=None, error_cb=None):
        """Configure the FPGA to autonomously read `addrs` (1..16 word
        addresses) every `period_clks` FPGA clock cycles (>= 2) until
        `stop_periodic()` or any new hexbus command is issued.

        Each received sample invokes `sample_cb(addr, value)` on the reader
        thread if provided; otherwise samples are queued for
        `get_periodic_sample()`.
        """
        addr_list = [int(a) & 0xFFFFFFFC for a in addrs]
        if not (1 <= len(addr_list) <= MAX_SCAN):
            raise ValueError(f"addrs must contain 1..{MAX_SCAN} addresses")
        period = int(period_clks)
        if not (2 <= period <= 0xFFFFFFFF):
            raise ValueError("period_clks must be in 2..0xFFFFFFFF")
        with self._lock:
            if self.hbauto is None and self.ser is not None and self._running:
                self.read_burst(addr_list[0], 2, inc=False)    # probe the bridge
            if self.hbauto is False:
                raise HexbusError(tr("The FPGA hexbus bridge has no hbauto (periodic scan)"))
            if self.ser is None:
                raise HexbusError(tr("Not connected"))
            if not self._running:
                raise HexbusError(tr("Connection lost (serial port read failed); reconnect"))
            self._stop_periodic_locked()
            for q in (self._rx, self._stream_q):
                while not q.empty():
                    try:
                        q.get_nowait()
                    except queue.Empty:
                        break
            if len(addr_list) == 1:
                payload = f"S0\nA{addr_list[0]:x}S{period:x}\n"
            else:
                payload = "S0\n" + "".join(f"A{a:x}S1\n" for a in addr_list) + f"S{period:x}\n"
            self._periodic_cb = sample_cb
            self._periodic_err_cb = error_cb
            self._periodic_addr = addr_list[0]
            self._periodic_active = True
            self._cur_addr = None
            if not self.quiet:
                self.log_cb("TX", f"PERIODIC x{len(addr_list)} every {period} clks")
            self.scan = (list(addr_list), period)       # the scan list (valid while periodic_active)
            self._txn("P", addr_list[0], list(addr_list), len(addr_list))
            try:
                self.ser.write(payload.encode("ascii"))
                self.tx_bytes += len(payload)
            except Exception as exc:
                self._periodic_active = False
                self._running = False
                raise HexbusError(tr("Serial write failed: {0}").format(exc)) from exc

    def stop_periodic(self, drain_s=0.025):
        """Stop autonomous periodic streaming on the FPGA and drain in-flight
        samples."""
        with self._lock:
            self._stop_periodic_locked(drain_s=drain_s)

    def get_periodic_sample(self, timeout=None):
        """Pop one `(addr, value)` tuple queued by `start_periodic(..., sample_cb=None)`."""
        t = self.timeout if timeout is None else timeout
        try:
            return self._stream_q.get(timeout=t)
        except queue.Empty as exc:
            raise HexbusError(tr("Timeout waiting for periodic sample")) from exc


def run_batch(link, steps):
    """Run [('read', addr, _), ('write', addr, value), ...] on `link`.

    Consecutive writes to the same address are coalesced into `link.write_many`
    and consecutive incrementing or same-address reads are coalesced into
    `link.read_burst` when available, preserving exact execution order and
    returning `(out, reads)`.
    """
    out, reads = [], []
    i, n = 0, len(steps)
    has_many = hasattr(link, "write_many")
    has_burst = hasattr(link, "read_burst")
    while i < n:
        kind, addr, value = steps[i]
        if kind == "read":
            aligned = addr & 0xFFFFFFFC
            j = i + 1
            inc = None
            if has_burst and j < n and steps[j][0] == "read":
                nxt = steps[j][1] & 0xFFFFFFFC
                if nxt == ((aligned + 4) & 0xFFFFFFFF):
                    inc = True
                    j += 1
                    while (j < n and steps[j][0] == "read"
                           and (steps[j][1] & 0xFFFFFFFC) == ((aligned + 4 * (j - i)) & 0xFFFFFFFF)):
                        j += 1
                elif nxt == aligned:
                    inc = False
                    j += 1
                    while j < n and steps[j][0] == "read" and (steps[j][1] & 0xFFFFFFFC) == aligned:
                        j += 1
            if inc is not None:
                vals = link.read_burst(addr, j - i, inc=inc)
                for k, v in enumerate(vals):
                    out.append(v)
                    reads.append((steps[i + k][1], v))
            else:
                v = link.read(addr)
                out.append(v)
                reads.append((addr, v))
            i = j
        else:
            j = i + 1
            if has_many:
                while j < n and steps[j][0] == "write" and steps[j][1] == addr:
                    j += 1
            if j - i >= 2:
                link.write_many(addr, [steps[k][2] for k in range(i, j)])
                out.extend([None] * (j - i))
            else:
                link.write(addr, value)
                out.append(None)
            i = j
    return out, reads


class SimulatedHexbus:
    """Offline model of hexbus + hbauto + ZipCPU axilgpio at 0x60000000.

    Any other address behaves as plain 32-bit memory, which allows new IPs
    to be exercised without hardware.
    """

    GPIO_BASE = 0x60000000
    UART_BASE = 0x60001000   # axiluart_phy model, TX looped back to RX
    SIM_CLK_HZ = 50_000_000

    def __init__(self, hbauto=True):
        # hbauto=False models a bridge built before hbauto (checked against that RTL):
        # `R<count>` reads one word, `S...` is ignored without an answer.
        self.hbauto = hbauto
        self._out = bytearray()
        self._lock = threading.Lock()
        self._mem = {}
        self._gpio_out = 0
        self._changed = 0
        self._mask = 0
        self._last_in = self._gpio_in()
        self._reset_state()
        self._last_idle = time.monotonic()
        self._uart_setup = 0x400001B2
        self._uart_rx = []          # RXREG words: data | per-byte flags
        self._uart_phy = {0x10: 0xC2, 0x14: 0x00FA0032}
        self._uart_next_msg = time.monotonic() + 3.0

    def _reset_state(self):
        self._addr, self._inc, self._cmd, self._word = 0, True, None, 0
        self._newaddr = True
        self._scan_list = []
        self._scan_active = False
        self._scan_period_s = 0.0
        self._scan_next = 0.0
        self._scan_addr_loaded = False

    @staticmethod
    def _gpio_in():
        return int(time.monotonic() * 2) & 0x1F

    # -- pyserial-like interface
    def write(self, data):
        with self._lock:
            for b in data:
                self._process(chr(b & 0x7F))
        return len(data)

    def read(self, n=1):
        time.sleep(0.01)
        with self._lock:
            now = time.monotonic()
            if self._scan_active and now >= self._scan_next:
                self._emit_scan_sweep()
                self._scan_next = now + self._scan_period_s
                self._last_idle = now
            if not self._out and now - self._last_idle > 2.0:
                self._out += b"Z"
                self._last_idle = now
            chunk, self._out = bytes(self._out[:n]), self._out[n:]
        return chunk

    def close(self):
        pass

    # -- protocol model
    def _respond(self, text):
        self._out += (text + "\r\n").encode("ascii")

    def _emit_scan_sweep(self):
        parts = []
        if len(self._scan_list) == 1:
            addr = self._scan_list[0]
            if not self._scan_addr_loaded:
                parts.append(f"A{addr | 1:08x}")
                self._scan_addr_loaded = True
            parts.append(f"R{self._bus_read(addr):08x}")
        else:
            for addr in self._scan_list:
                parts.append(f"A{addr | 1:08x}")
                parts.append(f"R{self._bus_read(addr):08x}")
        self._respond("".join(parts))

    def _process(self, c):
        if c == "T":
            self._reset_state()
            self._respond("T")
        elif c in "RWAS":
            self._execute()
            self._cmd, self._word = c, 0
        elif c in _HEX:
            self._word = ((self._word << 4) | _HEX.index(c)) & 0xFFFFFFFF
        else:
            self._execute()
            self._cmd = None

    def _execute(self):
        cmd, word = self._cmd, self._word
        self._cmd = None
        if cmd is None:
            return
        # Any incoming command stops periodic scan (mirrors hbauto.v)
        self._scan_active = False
        self._scan_addr_loaded = False
        if cmd == "S":
            if not self.hbauto:
                return
            if word == 0:
                self._scan_list.clear()
            elif word == 1:
                if len(self._scan_list) < MAX_SCAN:
                    self._scan_list.append(self._addr)
            else:
                if not self._scan_list:
                    self._scan_list.append(self._addr)
                self._scan_period_s = max(0.005, word / self.SIM_CLK_HZ)
                self._scan_active = True
                self._scan_next = time.monotonic()
            return
        if cmd == "A":
            if word & 2:
                self._addr = (self._addr + (word & ~3)) & 0xFFFFFFFC
            else:
                self._addr = word & 0xFFFFFFFC
            self._inc = not (word & 1)
            self._newaddr = True
        elif cmd == "W":
            prefix = f"A{self._addr | (0 if self._inc else 1):08x}" if self._newaddr else ""
            self._newaddr = False
            self._bus_write(self._addr, word)
            self._respond(prefix + "K00000000")
            if self._inc:
                self._addr = (self._addr + 4) & 0xFFFFFFFC
        elif cmd == "R":
            count = word if word > 1 and self.hbauto else 1
            parts = []
            if self._newaddr:
                parts.append(f"A{self._addr | (0 if self._inc else 1):08x}")
                self._newaddr = False
            for _ in range(count):
                parts.append(f"R{self._bus_read(self._addr):08x}")
                if self._inc:
                    self._addr = (self._addr + 4) & 0xFFFFFFFC
            self._respond("".join(parts))

    def _update_inputs(self):
        now = self._gpio_in()
        self._changed |= now ^ self._last_in
        self._last_in = now

    def _uart_tick(self):
        now = time.monotonic()
        if now >= self._uart_next_msg:
            self._uart_next_msg = now + 5.0
            self._uart_rx += list(b"SIM: hello from UART0\r\n")
            del self._uart_rx[:-16 * 4]

    def _uart_write(self, off, value):
        if off == 0x00:
            self._uart_setup = (value & 0x3FFFFFFF) | 0x40000000
            self._uart_rx.clear()
        elif off == 0x0C and not value & 0x1200:
            self._uart_rx.append(value & 0xFF)
        elif off in (0x10, 0x14):
            self._uart_phy[off] = value & (0xFF if off == 0x10 else 0xFFFFFFFF)

    def _uart_read(self, off):
        self._uart_tick()
        if off == 0x00:
            return self._uart_setup
        if off == 0x04:
            n = min(len(self._uart_rx), 1023)
            return (4 << 28) | (16 << 18) | (3 << 16) | (4 << 12) | (n << 2) \
                | ((n >= 8) << 1) | (n > 0)
        if off == 0x08:
            if not self._uart_rx:
                return 0x100
            return self._uart_rx.pop(0) & 0x60FF
        if off == 0x18:
            return 0x0F
        return self._uart_phy.get(off, 0)

    def _bus_write(self, addr, value):
        uoff = addr - self.UART_BASE
        if 0 <= uoff < 0x20:
            self._uart_write(uoff, value)
            return
        off = addr - self.GPIO_BASE
        if 0 <= off < 0x20:
            self._update_inputs()
            if off == 0x00:
                self._gpio_out = value
            elif off == 0x04:
                self._gpio_out |= value
            elif off == 0x08:
                self._gpio_out &= ~value
            elif off == 0x0C:
                self._gpio_out ^= value
            elif off == 0x14:
                self._changed &= ~value
            elif off == 0x18:
                self._mask = value & 0x1F
            self._gpio_out &= 0x3FFFFFFF
        else:
            self._mem[addr] = value & 0xFFFFFFFF

    def _bus_read(self, addr):
        uoff = addr - self.UART_BASE
        if 0 <= uoff < 0x20:
            return self._uart_read(uoff)
        off = addr - self.GPIO_BASE
        if 0 <= off < 0x20:
            self._update_inputs()
            return {0x00: self._gpio_out, 0x04: self._gpio_out,
                    0x08: self._gpio_out, 0x0C: self._gpio_out,
                    0x10: self._last_in, 0x14: self._changed,
                    0x18: self._mask,
                    0x1C: self._changed & ~self._mask & 0x1F}[off & 0x1C]
        return self._mem.get(addr, 0)
