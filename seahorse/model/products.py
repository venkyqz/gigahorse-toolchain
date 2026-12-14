"""Preserve each direct definition jointly with every future control test.

The abstraction supports one observed producer per fact, including the
producer of a jump target. It does not answer simultaneous return vectors.
"""

from __future__ import annotations

from collections import Counter, defaultdict, deque
from itertools import product
from math import prod

from semantics import Answer, Decline, Word, advance, possible, start
from slices import image

Column = frozenset[Word]
Box = tuple[Column, ...]


class Observations:
    def __init__(self, program):
        self.truth = program.truth
        self.signatures = {}

    def key(self, word):
        label, definition = word
        return label, self.truth.get(definition)

    def keys(self, col):
        result = self.signatures.get(col)
        if result is None:
            result = self.signatures[col] = frozenset(map(self.key, col))
        return result

    def merge(self, a: Box, b: Box) -> Box | None:
        """Test whether the hull introduces any new single-source observation.

        A distinguishing full word from one side and a distinguishing control
        class from the other may never occur in *different* columns.
        """
        aw = bw = ak = bk = False
        for x, y in zip(a, b, strict=True):
            if x == y:
                continue
            left, right = not x <= y, not y <= x
            if (left and bk) or (right and ak):
                return None
            kx, ky = self.keys(x), self.keys(y)
            lkey, rkey = left and not kx <= ky, right and not ky <= kx
            if (lkey and bw) or (rkey and aw):
                return None
            aw, bw = aw or left, bw or right
            ak, bk = ak or lkey, bk or rkey
        if not aw:
            return b
        if not bw:
            return a
        return tuple(x if x == y else x | y for x, y in zip(a, b, strict=True))

    def partition(self, col):
        classes = defaultdict(set)
        for word in col:
            classes[self.key(word)].add(word)
        return tuple(frozenset(group) for group in classes.values())


def restrict(row, i, values):
    if not values:
        return None
    if row[i] == values:
        return row
    return (*row[:i], values, *row[i + 1 :])


def branch(program, b, row, taken):
    if b.condition is None:
        return row
    x, invert = b.condition
    if x >= 0:
        return row if possible(program, x, taken != invert) else None
    i = (-1 - x) // 2
    return restrict(
        row, i, frozenset(w for w in row[i] if possible(program, w[1], taken != invert))
    )


class Products:
    """A worklist of exact projected products, seeded without a CFG."""

    def __init__(self, program, entry=0, height=0, limit=120000):
        self.program = program
        self.obs = Observations(program)
        self.root, words = start(entry, height)
        self.height = height
        self.initial = tuple(frozenset((w,)) for w in words)
        self.pending = deque()
        self.batches = defaultdict(list)
        self.seen = set()
        self.answer = Answer()
        self.limit = limit
        self.merges = self.tests = self.splits = self.steps = 0
        self.largest = 0
        self.copies = {}
        for b in program.values():
            # Untouched suffix words have no explicit copy in the prefix.
            reads = Counter((-1 - x) // 2 for x, _ in b.prefix if x < 0)
            self.copies[b.pc] = tuple(i for i, n in reads.items() if n > 1)

    def put(self, point, row):
        if (point, row) in self.seen:
            return
        batch = self.batches[point]
        if not batch:
            self.pending.append(point)
        for i, old in enumerate(batch):
            self.tests += 1
            joined = self.obs.merge(old, row)
            if joined is not None:
                self.merges += 1
                batch[i] = joined
                return
        batch.append(row)
        if len(batch) > self.limit:
            raise Decline("products")

    def emit(self, b, row, targets, h, m):
        # Splitting by control class suffices even when DUP has more than one
        # surviving copy. Producers of these copies are never observed jointly.
        split = [i for i in self.copies[b.pc] if len(row[i]) > 1 and len(self.obs.keys(row[i])) > 1]
        variants = product(*(self.obs.partition(row[i]) for i in split))
        for choice in variants:
            if split:
                self.splits += 1
                if self.splits > self.limit:
                    raise Decline("splits")
                local = list(row)
                for i, part in zip(split, choice, strict=True):
                    local[i] = part
            else:
                local = row
            post = tuple(image(x, y, local) for x, y in b.prefix) + row[b.need :]
            for pc in targets:
                self.put((pc, h, m), post)

    def process(self, s, row):
        b = self.program[s[0]]
        h, m = advance(b, s, self.height)
        for p, i, x in b.uses:
            if x < 0:
                self.answer.uses.update((p, i, y) for _, y in row[(-1 - x) // 2])
            else:
                self.answer.uses.add((p, i, x))
        if b.following is not None:
            dest = branch(self.program, b, row, False)
            if dest is not None:
                self.emit(b, dest, (b.following,), h, m)
        if not b.jump:
            return
        dest = branch(self.program, b, row, True)
        if dest is None:
            return
        tag, y = b.jump
        targets = set()
        for k, x in image(tag, y, dest):
            if not k:
                self.answer.unresolved.add(b.tail)
            else:
                self.answer.transfers.add((b.tail, k, x, m, h))
                if k > 0:
                    targets.add(k - 1)
        if not targets:
            return
        if tag < 0 and any(x == tag for x, _ in b.prefix):
            # The observed control word also contributes to the successor.
            i = (-1 - tag) // 2
            for pc in targets:
                selected = restrict(dest, i, frozenset(w for w in dest[i] if w[0] == pc + 1))
                self.emit(b, selected, (pc,), h, m)
        else:
            # Conditioning a product on a consumed coordinate leaves all other
            # coordinates unchanged. The transfer is shared across targets.
            self.emit(b, dest, targets, h, m)

    def solve(self):
        self.put(self.root, self.initial)
        while self.pending:
            point = self.pending.popleft()
            for row in self.batches.pop(point):
                key = (point, row)
                if key in self.seen:
                    continue
                self.seen.add(key)
                self.steps += 1
                if self.steps > self.limit:
                    raise Decline("products")
                self.largest = max(self.largest, prod(map(len, row)))
                self.process(point, row)
        return self.answer

    def stats(self):
        return {
            "states": self.steps,
            "tests": self.tests,
            "merges": self.merges,
            "split_variants": self.splits,
            "max_cardinality": self.largest,
        }
