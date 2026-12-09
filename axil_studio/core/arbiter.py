"""Sharing the Debug Bridge's link between its clients (the Debug Bridge itself and the IP
interfaces): who holds which part of the address space.

A client takes a lock of one of three modes:

    link        the whole link: nobody else gets any access until it is released. For work that
                needs every byte of the UART (line capture, line tests) or the FPGA periodic scan.
    exclusive   address windows (one IP, one sequencer's own registers, a few registers): other
                clients' reads and writes inside them wait; accesses elsewhere go on.
    guard       address windows that others may still read and write, but every write of another
                client inside them is reported (a warning to both sides). For an autonomous test
                that a stray write would disturb, without locking anyone out.

Conflicts when a lock is taken: a link lock conflicts with another client's link or exclusive
lock; an exclusive lock with another client's link lock and with another client's exclusive lock
over the same addresses. Guards never conflict. A client never conflicts with itself, and may hold
several locks.

No Qt here: the Debug Bridge page owns one Arbiter and asks it before every access; its interface
service parks requests that are blocked until a lock is released or the request's wait runs out.
"""

from dataclasses import dataclass, field

LINK, EXCLUSIVE, GUARD = "link", "exclusive", "guard"
MODES = (LINK, EXCLUSIVE, GUARD)


@dataclass
class Lock:
    id: int
    owner: object
    label: str                      # who holds it, for messages ("ARINC 429 interface")
    mode: str
    ranges: list = field(default_factory=list)      # [(lo, hi)] byte addresses, hi exclusive
    names: list = field(default_factory=list)       # what the ranges are, for messages

    def covers(self, addr):
        return self.mode == LINK or any(lo <= addr < hi for lo, hi in self.ranges)

    def overlaps(self, ranges):
        return any(lo < h and l < hi for lo, hi in self.ranges for l, h in ranges)

    def what(self):
        if self.mode == LINK:
            return "link"
        if self.names:
            return ", ".join(self.names)
        return ", ".join(f"0x{lo:08X}–0x{hi - 1:08X}" for lo, hi in self.ranges)

    def describe(self):
        return f"{self.what()} ({self.mode}, {self.label})"

    def to_dict(self):
        return {"lock": self.id, "mode": self.mode, "label": self.label, "names": list(self.names),
                "ranges": [[lo, hi] for lo, hi in self.ranges]}


class Blocked(Exception):
    """A lock or an access conflicts with `lock`, held by another client."""

    def __init__(self, lock):
        super().__init__(lock.describe())
        self.lock = lock


class Arbiter:
    def __init__(self):
        self.locks = {}             # id -> Lock
        self._next = 0
        self.listeners = []         # callables, called after every change

    # ------------------------------------------------------------ changes
    def _changed(self):
        for cb in list(self.listeners):
            cb()

    def conflict(self, owner, mode, ranges=()):
        """The lock of another client that keeps `owner` from taking this lock, or None."""
        for lk in self.locks.values():
            if lk.owner is owner or lk.mode == GUARD or mode == GUARD:
                continue
            if mode == LINK or lk.mode == LINK:
                return lk
            if lk.overlaps(ranges):
                return lk
        return None

    def acquire(self, owner, mode, ranges=(), names=(), label=""):
        if mode not in MODES:
            raise ValueError(f"lock mode must be one of {', '.join(MODES)}")
        ranges = [(int(lo), int(hi)) for lo, hi in ranges]
        if mode != LINK and not ranges:
            raise ValueError("a scoped lock needs at least one address range")
        if any(hi <= lo for lo, hi in ranges):
            raise ValueError("empty address range")
        other = self.conflict(owner, mode, ranges)
        if other is not None:
            raise Blocked(other)
        self._next += 1
        lk = Lock(self._next, owner, label, mode, [] if mode == LINK else ranges, list(names))
        self.locks[lk.id] = lk
        self._changed()
        return lk

    def release(self, lock_id=None, owner=None):
        """Release one lock (by id, only if `owner` holds it when given) or every lock of `owner`."""
        out = []
        for lk in list(self.locks.values()):
            if lock_id is not None and lk.id != lock_id:
                continue
            if owner is not None and lk.owner is not owner:
                continue
            out.append(self.locks.pop(lk.id))
        if out:
            self._changed()
        return out

    def clear(self):
        out = list(self.locks.values())
        self.locks.clear()
        if out:
            self._changed()
        return out

    # ------------------------------------------------------------ questions
    def held_by(self, owner):
        return [lk for lk in self.locks.values() if lk.owner is owner]

    def link_holder(self, exclude=None):
        """Another client's link lock (None: nobody holds the link)."""
        return next((lk for lk in self.locks.values() if lk.mode == LINK and lk.owner is not exclude), None)

    def holds_link(self, owner):
        return any(lk.mode == LINK and lk.owner is owner for lk in self.locks.values())

    def blocker(self, owner, addrs=(), ranges=()):
        """The lock of another client that keeps `owner` from accessing `addrs` (and the address
        ranges [(lo, hi)], e.g. a burst) now, or None. A link lock blocks every access."""
        for lk in self.locks.values():
            if lk.owner is owner or lk.mode == GUARD:
                continue
            if lk.mode == LINK:
                return lk
            if any(lk.covers(a) for a in addrs) or (ranges and lk.overlaps(ranges)):
                return lk
        return None

    def guards(self, owner, write_addrs):
        """[(guard lock of another client, [addresses written inside it])]."""
        out = []
        for lk in self.locks.values():
            if lk.mode != GUARD or lk.owner is owner:
                continue
            hit = [a for a in write_addrs if lk.covers(a)]
            if hit:
                out.append((lk, hit))
        return out

    def summary(self):
        return [lk.describe() for lk in self.locks.values()]
