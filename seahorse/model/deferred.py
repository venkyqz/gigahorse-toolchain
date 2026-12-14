"""A transient representation of the host's pointwise stack equations.

A slot is unoccupied, has one producer, or has several producers. The
first supporting edge is recorded for groups of positions. A lookup
walks these immutable links and expands unions only where necessary.
No solution of the control graph is required up front.
"""

from __future__ import annotations

from collections import Counter, defaultdict, deque
from collections.abc import Hashable, Iterable
from dataclasses import dataclass


def positions(mask: int):
    while mask:
        bit = mask & -mask
        yield bit.bit_length() - 1
        mask -= bit


@dataclass(frozen=True, slots=True)
class Transfer:
    """Negative entries are local origins, nonnegative entries are input indices."""

    prefix: tuple[int | None, ...]
    delta: int
    width: int = 71

    def __post_init__(self):
        if not 0 <= len(self.prefix) <= self.width or len(self.prefix) < self.delta:
            raise ValueError("prefix and suffix do not define a stack substitution")

    def select(self, i: int):
        if not 0 <= i < self.width:
            raise IndexError(i)
        return self.prefix[i] if i < len(self.prefix) else i - self.delta

    def image(self, bits: int) -> int:
        shift = self.delta
        out = (bits << shift) if shift >= 0 else (bits >> -shift)
        out &= ((1 << self.width) - 1) ^ ((1 << len(self.prefix)) - 1)
        for i, j in enumerate(self.prefix):
            if j is not None and 0 <= j < self.width and bits >> j & 1:
                out |= 1 << i
        return out

    def local(self, enabled: set[int]) -> int:
        return sum(
            1 << i for i, v in enumerate(self.prefix) if v is not None and v < 0 and v in enabled
        )


class Deferred[Node: Hashable]:
    """Monotone insertions of nodes, edges and newly modeled definitions.

    Snapshot queries are exact after flush(). Clients must reissue a set
    query after new edges, even when the conflict bit was already set.
    """

    def __init__(self, transfers: dict[Node, Transfer], enabled: Iterable[int] = ()):
        self.transfers = transfers
        self.enabled = set(enabled)
        self.incoming = defaultdict(dict)
        self.outgoing = defaultdict(dict)
        self.occupied = defaultdict(int)
        self.conflicts = defaultdict(int)
        self.first = defaultdict(dict)
        self.local = {q: t.local(self.enabled) for q, t in transfers.items()}
        self.work = deque()
        self.stats = Counter()

    def connect(self, p: Node, q: Node):
        if q in self.outgoing[p]:
            return
        if self.transfers[p].width != self.transfers[q].width:
            raise ValueError("different stack bounds")
        self.outgoing[p][q] = None
        self.incoming[q][p] = None
        t = self.transfers[p]
        self._arrive(p, q, self.local[p] | t.image(self.occupied[p]), t.image(self.conflicts[p]))

    def enable(self, p: Node, slots: int):
        """A host modeling predicate can acquire a new local literal late."""
        local = self.local[p]
        for i in positions(slots):
            origin = self.transfers[p].select(i)
            if origin is None or origin >= 0:
                raise ValueError("not a local origin")
        self.local[p] |= slots
        for q in self.outgoing[p]:
            self._arrive(p, q, slots & ~local, 0)

    def first_origin(self, q: Node, i: int) -> int:
        """The first producer is stable. Its parent became occupied earlier."""
        while True:
            self.stats["walk_steps"] += 1
            p = next(src for src, mask in self.first[q].items() if mask >> i & 1)
            x = self.transfers[p].select(i)
            assert x is not None
            if x < 0:
                return x
            q, i = p, x

    def _arrive(self, p: Node, q: Node, present: int, multi: int):
        if not (present | multi):
            return
        self.stats["deliveries"] += 1
        added = present & ~self.occupied[q]
        multiple = multi & ~self.conflicts[q]
        compare = present & self.occupied[q] & ~(multi | self.conflicts[q])
        if added:
            self.first[q][p] = self.first[q].get(p, 0) | added
            self.occupied[q] |= added
        for i in positions(compare):
            self.stats["overlap_tests"] += 1
            x = self.transfers[p].select(i)
            assert x is not None
            origin = x if x < 0 else self.first_origin(p, x)
            if origin != self.first_origin(q, i):
                multiple |= 1 << i
        if added or multiple:
            self.conflicts[q] |= multiple
            self.work.append((q, added, multiple))

    def flush(self):
        # Events are FIFO. A late edge receives both current masks on insertion.
        while self.work:
            p, added, conflicts = self.work.popleft()
            t = self.transfers[p]
            born = t.image(added)
            more = t.image(conflicts)
            for q in self.outgoing[p]:
                self._arrive(p, q, born, more)

    def lookup(self, q: Node, i: int) -> set[int]:
        self.flush()
        if not (self.occupied[q] >> i & 1):
            return set()
        if not (self.conflicts[q] >> i & 1):
            return {self.first_origin(q, i)}
        result = set()
        seen = set()
        todo = [(q, i)]
        while todo:
            point = todo.pop()
            if point in seen:
                continue
            seen.add(point)
            s, j = point
            if not (self.occupied[s] >> j & 1):
                continue
            if not (self.conflicts[s] >> j & 1):
                result.add(self.first_origin(s, j))
                continue
            self.stats["unions_read"] += 1
            for parent in self.incoming[s]:
                x = self.transfers[parent].select(j)
                if x is None:
                    continue
                if x >= 0:
                    if x < self.transfers[parent].width:
                        todo.append((parent, x))
                elif self.local[parent] >> j & 1:
                    result.add(x)
        return result
