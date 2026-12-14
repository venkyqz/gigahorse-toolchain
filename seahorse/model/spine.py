"""A sparse immutable stack with affine suffix views.

The stack is a representation of the host's per-position *sets*, with no
additional path sensitivity. Slots grow away from the top. A reference
contains the first modeled position and a clipping boundary, so shifting
a previously truncated stack cannot make a discarded value reappear.
"""

from __future__ import annotations

from collections import Counter, defaultdict, deque
from collections.abc import Hashable, Iterable, Mapping
from dataclasses import dataclass

from bands import Summary
from deferred import Transfer, positions

Node = Hashable
Values = frozenset[int]


@dataclass(frozen=True, slots=True, eq=False)
class Link:
    values: Values
    gap: int
    tail: Link | None


@dataclass(frozen=True, slots=True)
class View:
    head: Link | None = None
    pos: int = 0
    stop: int = 0

    def rest(self) -> View:
        cell = self.head
        assert cell is not None
        j = self.pos + cell.gap
        if cell.tail is None or j >= self.stop:
            return EMPTY
        return View(cell.tail, j, self.stop)

    def shift(self, delta: int, width: int) -> View:
        if self.head is None:
            return EMPTY
        if not delta:
            return self
        pos = self.pos + delta
        assert pos >= 0
        if pos >= width:
            return EMPTY
        return View(self.head, pos, min(width, self.stop + delta))

    def entries(self):
        curr = self
        while curr.head is not None:
            yield curr.pos, curr.head.values
            curr = curr.rest()


EMPTY = View()


@dataclass(frozen=True, slots=True)
class Compiled:
    prefix: tuple[int | None, ...]
    delta: int
    drop: int
    inspect: int
    width: int

    @classmethod
    def of(cls, t: Transfer):
        # The last touched position may already be in the right place.
        # A prefix selector can still read *past* the shared suffix cut.
        size = len(t.prefix)
        while size > max(0, t.delta) and t.prefix[size - 1] == size - 1 - t.delta:
            size -= 1
        prefix = t.prefix[:size]
        drop = size - t.delta
        read = max((i + 1 for i in prefix if i is not None and 0 <= i < t.width), default=0)
        return cls(prefix, t.delta, drop, max(drop, read), t.width)


class Spine[BlockKey: Hashable]:
    """One view per reachable node, one shared selector map per block."""

    def __init__(self, blocks: Mapping[BlockKey, Transfer], enabled: Iterable[int] = ()):
        self.width = next(iter(blocks.values())).width if blocks else 71
        if any(t.width != self.width for t in blocks.values()):
            raise ValueError("bounds differ")
        self.compiled = {b: Compiled.of(t) for b, t in blocks.items()}
        self.selected = set(enabled)
        self.local_users = defaultdict(set)
        self.contexts = defaultdict(list)
        for b, op in self.compiled.items():
            for x in op.prefix:
                if x is not None and x < 0:
                    self.local_users[x].add(b)
        self.block = {}
        self.roots = {}
        self.edges = defaultdict(dict)
        self.queue = deque()
        self.pending = set()
        self.stats = Counter()

    def _queue(self, q):
        if q not in self.pending:
            self.pending.add(q)
            self.queue.append(q)

    def reach(self, q, b):
        if q in self.block:
            if self.block[q] != b:
                raise ValueError("ambiguous block")
            return
        self.block[q] = b
        self.roots[q] = EMPTY
        self.contexts[b].append(q)
        self._queue(q)

    def connect(self, p, q):
        if p not in self.block or q not in self.block:
            raise KeyError("unregistered endpoint")
        if q not in self.edges[p]:
            self.edges[p][q] = None
            self._queue(p)

    def enable(self, v):
        if v in self.selected:
            return
        self.selected.add(v)
        for b in self.local_users[v]:
            for q in self.contexts[b]:
                self._queue(q)

    def cons(self, pos: int, values: Values, tail: View) -> View:
        assert values and 0 <= pos < self.width
        self.stats["allocations"] += 1
        if tail.head is None:
            return View(Link(values, 0, None), pos, self.width)
        assert pos < tail.pos
        return View(Link(values, tail.pos - pos, tail.head), pos, tail.stop)

    def apply(self, b: BlockKey, before: View) -> View:
        op = self.compiled[b]
        values = {}
        cursor = suffix = before
        while cursor.head is not None and cursor.pos < op.inspect:
            self.stats["prefix_reads"] += 1
            i = cursor.pos
            values[i] = cursor.head.values
            cursor = cursor.rest()
            if i < op.drop:
                suffix = cursor
        after = suffix.shift(op.delta, self.width)
        if after.head is not None:
            self.stats["shared_tails"] += 1
        for i in reversed(range(len(op.prefix))):
            x = op.prefix[i]
            if x is None:
                continue
            if x < 0:
                if x in self.selected:
                    after = self.cons(i, frozenset((x,)), after)
            elif x in values:
                after = self.cons(i, values[x], after)
        return after

    def join(self, a: View, b: View) -> View:
        # Test physical identity only as a sufficient reason to stop.
        # Distinct layouts with the same active values return the old view.
        if b.head is None:
            return a
        if a.head is None:
            return b
        if a == b:
            self.stats["same_tail"] += 1
            return a
        self.stats["comparisons"] += 1
        if a.pos < b.pos:
            left = a.rest()
            tail = self.join(left, b)
            return a if left == tail else self.cons(a.pos, a.head.values, tail)
        if b.pos < a.pos:
            right = b.rest()
            tail = self.join(a, right)
            return b if right == tail else self.cons(b.pos, b.head.values, tail)
        left, right = a.rest(), b.rest()
        tail = self.join(left, right)
        if tail == left and b.head.values <= a.head.values:
            return a
        if tail == right and a.head.values <= b.head.values:
            return b
        return self.cons(a.pos, a.head.values | b.head.values, tail)

    def flush(self):
        while self.queue:
            p = self.queue.popleft()
            self.pending.remove(p)
            if not self.edges[p]:
                continue
            self.stats["applications"] += 1
            view = self.apply(self.block[p], self.roots[p])
            for q in self.edges[p]:
                self.stats["deliveries"] += 1
                old = self.roots[q]
                result = self.join(old, view)
                if result != old:
                    self.roots[q] = result
                    self._queue(q)

    def active_nodes(self):
        """Count distinct retained nodes, including any physically shared hidden suffix."""
        seen = set()
        for view in self.roots.values():
            p = view.head
            while p is not None and p not in seen:
                seen.add(p)
                p = p.tail
        return len(seen)


class Incremental[BlockKey: Hashable](Spine[BlockKey]):
    """Carry the set of positions that grew since the last propagation.

    A new edge gets a full snapshot. Existing edges get the image of the
    change mask. An input with a single supplier can adopt the view directly.
    """

    def __init__(self, blocks: Mapping[BlockKey, Transfer], enabled: Iterable[int] = ()):
        super().__init__(blocks, enabled)
        self.maps = {b: Summary.compile(t) for b, t in blocks.items()}
        self.fresh = {b: t.local(self.selected) for b, t in self.maps.items()}
        self.occupied = defaultdict(int)
        self.dirty = defaultdict(int)
        self.writes = defaultdict(int)
        self.added = defaultdict(set)
        self.degree = Counter()
        self.watched = {}
        self.updates = defaultdict(int)

    def connect(self, p, q):
        if q in self.edges[p]:
            return
        super().connect(p, q)
        self.degree[q] += 1
        self.added[p].add(q)

    def enable(self, v):
        if v in self.selected:
            return
        super().enable(v)
        for b in self.local_users[v]:
            generated = self.maps[b].local({v})
            self.fresh[b] |= generated
            for q in self.contexts[b]:
                self.writes[q] |= generated

    def watch(self, q, mask: int):
        """Subscribe to inputs. A new subscriber also sees existing facts."""
        if q not in self.block:
            raise KeyError(q)
        if mask < 0 or mask >> self.width:
            raise ValueError("input mask outside the stack bound")
        prev = self.watched.get(q, 0)
        self.watched[q] = prev | mask
        initial = self.occupied[q] & mask & ~prev
        if initial:
            self.updates[q] |= initial

    def changes(self) -> dict[Node, int]:
        self.flush()
        changes = self.updates
        self.updates = defaultdict(int)
        return changes

    def project(self, q, mask: int, *, output=False, tracked=False) -> dict[int, Values]:
        """Read original slot sets without building the entire output relation."""
        if mask < 0 or mask >> self.width:
            raise ValueError("query outside the stack bound")
        self.flush()
        b = self.block[q]
        requested = (self.maps[b].pull(mask) if output else mask) & self.occupied[q]
        result = {}
        if requested:
            for i, values in self.roots[q].entries():
                if requested >> i & 1:
                    result[i] = values
                    requested ^= 1 << i
                    if not requested:
                        break
        if not output:
            return result
        local = self.compiled[b]
        after = {}
        for i in positions(mask):
            x = local.prefix[i] if i < len(local.prefix) else i - local.delta
            if x is None:
                continue
            if x < 0:
                if not tracked or x in self.selected:
                    after[i] = frozenset((x,))
            elif x in result:
                after[i] = result[x]
        return after

    def merge(self, a: View, b: View, mask: int) -> tuple[View, int]:
        """The accumulator already includes every unmarked contribution from b."""
        if not mask or b.head is None or a == b:
            return a, 0
        if a.head is None:
            return b, mask
        self.stats["comparisons"] += 1
        if a.pos < b.pos:
            tail, d = self.merge(a.rest(), b, mask)
            return (self.cons(a.pos, a.head.values, tail), d) if d else (a, 0)
        flag = 1 << b.pos
        if b.pos < a.pos:
            assert mask & flag
            right = b.rest()
            tail, d = self.merge(a, right, mask & ~flag)
            return (b if right == tail else self.cons(b.pos, b.head.values, tail)), d | flag
        left, right = a.rest(), b.rest()
        tail, d = self.merge(left, right, mask & ~flag)
        if mask & flag and not b.head.values <= a.head.values:
            d |= flag
        if not d:
            return a, 0
        if tail == right and a.head.values <= b.head.values:
            return b, d
        return self.cons(a.pos, a.head.values | b.head.values, tail), d

    def flush(self):
        while self.queue:
            p = self.queue.popleft()
            self.pending.remove(p)
            block = self.block[p]
            op = self.maps[block]
            changed = self.dirty.pop(p, 0)
            writes = self.writes.pop(p, 0)
            new = self.added.pop(p, ())
            if not self.edges[p]:
                continue
            delta = op.image(changed) | writes
            if not delta and not new:
                continue
            whole = op.image(self.occupied[p]) | self.fresh[block] if new else 0
            if not (delta or whole):
                continue
            self.stats["applications"] += 1
            view = self.apply(block, self.roots[p])
            for q in self.edges[p]:
                mask = whole if q in new else delta
                if not mask:
                    continue
                self.stats["deliveries"] += 1
                if self.degree[q] == 1:
                    result, d = view, mask
                    self.stats["single"] += 1
                else:
                    result, d = self.merge(self.roots[q], view, mask)
                if d:
                    self.roots[q] = result
                    self.occupied[q] |= d
                    self.dirty[q] |= d
                    affected = self.watched.get(q, 0) & d
                    if affected:
                        self.updates[q] |= affected
                    self._queue(q)
