"""Exact products of independent binary choices on EVM stack words.

An occurrence of a choice carries the two words associated with the same
bit, even across different slots. Slots need not be adjacent. The anchor
of each bit is its first slot. Its two words are ordered at that slot.
"""

from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass
from itertools import product

from semantics import Answer, Decline, Word, advance, possible, start


@dataclass(frozen=True, slots=True)
class Choice:
    anchor: int
    zero: Word
    one: Word


Cell = Word | Choice
Row = tuple[Cell, ...]


def canonical(cells):
    """Restore anchors and orientations after projection or permutation."""
    positions = {}
    result = []
    for i, x in enumerate(cells):
        if not isinstance(x, Choice):
            result.append(x)
        elif x.zero == x.one:
            result.append(x.zero)
        else:
            anchor, flip = positions.setdefault(x.anchor, (i, x.one < x.zero))
            result.append(Choice(anchor, x.one, x.zero) if flip else Choice(anchor, x.zero, x.one))
    return tuple(result)


def rank(row):
    return sum(isinstance(x, Choice) and x.anchor == i for i, x in enumerate(row))


def covers(broad: Row, narrow: Row) -> bool:
    """The narrow row assigns one constant or signed bit to each broad bit."""
    bits = {}
    for x, y in zip(broad, narrow, strict=True):
        if not isinstance(x, Choice):
            if x != y:
                return False
            continue
        if isinstance(y, Choice):
            if (y.zero, y.one) == (x.zero, x.one):
                value = y.anchor + 2
            elif (y.zero, y.one) == (x.one, x.zero):
                value = -y.anchor - 2
            else:
                return False
        elif y == x.zero:
            value = -1
        elif y == x.one:
            value = 1
        else:
            return False
        if bits.setdefault(x.anchor, value) != value:
            return False
    return True


def join(a: Row, b: Row) -> Row | None:
    """Represent the exact union in one canonical row iff that is possible."""
    if a == b:
        return a
    left, right = rank(a), rank(b)
    if left != right:
        large, small = (a, b) if left > right else (b, a)
        return large if covers(large, small) else None
    # Two non-containing rows have to be complementary halves. A half
    # pins one bit, or equates two bits up to a possible negation.
    axis = None
    difference = []
    for i, (x, y) in enumerate(zip(a, b, strict=True)):
        if x == y:
            continue
        difference.append(i)
        if isinstance(x, Choice):
            if (
                not isinstance(y, Choice)
                or x.anchor != y.anchor
                or x.zero != y.one
                or x.one != y.zero
            ):
                return None
            kind = x.anchor
        elif isinstance(y, Choice):
            return None
        else:
            kind = -1
        if axis is None:
            axis = kind
        elif axis != kind:
            return None
    p = difference[0]
    out = list(a)
    for j in difference:
        x, y = a[j], b[j]
        if isinstance(x, Choice):
            out[j] = Choice(p, x.zero, x.one)
        else:
            assert not isinstance(y, Choice)
            out[j] = Choice(p, x, y)
    return canonical(out)


def fix(row: Row, anchor: int, one: bool) -> Row:
    return tuple(
        (x.one if one else x.zero) if isinstance(x, Choice) and x.anchor == anchor else x
        for x in row
    )


def restrict(row, i, test):
    x = row[i]
    if not isinstance(x, Choice):
        return row if test(x) else None
    zero, one = test(x.zero), test(x.one)
    if zero == one:
        return row if zero else None
    return fix(row, x.anchor, one)


def read(x, y, row):
    if x >= 0:
        return x, y
    slot = row[(-1 - x) // 2]
    if y < 0:
        return slot
    if isinstance(slot, Choice):
        a, b = (slot.zero[0], y), (slot.one[0], y)
        return a if a == b else Choice(slot.anchor, a, b)
    return slot[0], y


def expand(row):
    keys = [i for i, x in enumerate(row) if isinstance(x, Choice) and x.anchor == i]
    for bits in product((False, True), repeat=len(keys)):
        values = dict(zip(keys, bits, strict=True))
        yield tuple(
            (x.one if values[x.anchor] else x.zero) if isinstance(x, Choice) else x for x in row
        )


def branch(program, block, row, taken):
    if block.condition is None:
        return row
    x, inv = block.condition
    if x >= 0:
        return row if possible(program, x, taken != inv) else None
    return restrict(row, (-1 - x) // 2, lambda w: possible(program, w[1], taken != inv))


def apply(block, row):
    prefix = tuple(read(x, y, row) for x, y in block.prefix)
    return canonical(prefix + row[block.need :])


class Binary:
    """Join pending arrivals at the same block, height and entry effect."""

    def __init__(self, program, entry=0, height=0, limit=120000, outputs=False):
        self.program = program
        self.root, self.initial = start(entry, height)
        self.height = height
        self.limit = limit
        self.outputs = outputs
        self.batches = defaultdict(list)
        self.pending = deque()
        self.seen = set()
        self.answer = Answer()
        self.tests = self.merges = self.steps = self.max_rank = 0

    def put(self, state, row):
        if (state, row) in self.seen:
            return
        batch = self.batches[state]
        if not batch:
            self.pending.append(state)
        for i, existing in enumerate(batch):
            self.tests += 1
            combined = join(existing, row)
            if combined is not None:
                batch[i] = combined
                self.merges += 1
                return
        batch.append(row)

    def emit(self, b, s, row):
        h, m = advance(b, s, self.height)
        for pc, i, x in b.uses:
            if x >= 0:
                self.answer.uses.add((pc, i, x))
            else:
                v = row[(-1 - x) // 2]
                if isinstance(v, Choice):
                    self.answer.uses.add((pc, i, v.zero[1]))
                    self.answer.uses.add((pc, i, v.one[1]))
                else:
                    self.answer.uses.add((pc, i, v[1]))
        if b.following is not None:
            arm = branch(self.program, b, row, False)
            if arm is not None:
                self.put((b.following, h, m), apply(b, arm))
        if not b.jump:
            return
        arm = branch(self.program, b, row, True)
        if arm is None:
            return
        tag, origin = b.jump
        target = read(tag, origin, arm)
        values = (target.zero, target.one) if isinstance(target, Choice) else (target,)
        for k, d in values:
            if k == 0:
                self.answer.unresolved.add(b.tail)
                continue
            self.answer.transfers.add((b.tail, k, d, m, h))
            if k < 0 and not self.outputs:
                continue
            child = arm
            if isinstance(target, Choice):
                child = fix(arm, target.anchor, (k, d) == target.one)
            post = apply(b, child)
            if k > 0:
                self.put((k - 1, h, m), post)
            else:
                for out in expand(post):
                    self.answer.outputs.add((b.tail, k, d, m, tuple(w[1] for w in out)))
                    if len(self.answer.outputs) > self.limit:
                        raise Decline("outputs")

    def solve(self):
        self.put(self.root, self.initial)
        while self.pending:
            s = self.pending.popleft()
            for row in self.batches.pop(s):
                if (s, row) in self.seen:
                    continue
                self.seen.add((s, row))
                self.steps += 1
                if self.steps > self.limit:
                    raise Decline("choices")
                self.max_rank = max(self.max_rank, rank(row))
                self.emit(self.program[s[0]], s, row)
        return self.answer

    def stats(self):
        return {
            "states": self.steps,
            "tests": self.tests,
            "merges": self.merges,
            "max_rank": self.max_rank,
        }
