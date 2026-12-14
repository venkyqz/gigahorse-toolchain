"""Discharge control obligations using a converged upper bound on reachable words."""

from __future__ import annotations

from collections import deque

from semantics import Decline, advance, start
from sparse import Sparse


class Alphabet:
    """A word carries only a target class and a three-valued truth class.

    There are three bits per label: zero, nonzero, and unspecified. An
    unspecified producer enables both branches, even under repeated tests.
    """

    def __init__(self, program):
        self.labels = [0, *(p + 1 for p in program)]
        self.index = {v: 3 * i for i, v in enumerate(self.labels)}
        self.first = ((1 << (3 * len(self.labels))) - 1) // 7
        self.truth = program.truth
        self.allowed = (self.first * 5, self.first * 6)

    def word(self, tag, producer):
        offset = self.index[max(0, tag)]
        return 1 << (offset + self.truth.get(producer, 2))

    def test(self, coord, value):
        if coord % 2:
            return self.allowed[value]
        return 7 << self.index[value]

    def transfer(self, expr, stack):
        x, y = expr
        if x >= 0:
            return self.word(x, y)
        bits = stack[(-1 - x) // 2]
        if y < 0:
            return bits
        tags = (bits | bits >> 1 | bits >> 2) & self.first
        return tags << self.truth.get(y, 2)

    def destinations(self, bits):
        tags = ((bits | bits >> 1 | bits >> 2) & self.first) & ~1
        while tags:
            bit = tags & -tags
            yield self.labels[(bit.bit_length() - 1) // 3] - 1
            tags -= bit


def envelope(program, alphabet, entry, height, budget):
    """Compute a may invariant, never exposing an intermediate ascending iterate."""
    root, inputs = start(entry, height)
    values = {root: tuple(alphabet.word(*w) for w in inputs)}
    work = deque([root])
    pending = {root}
    steps = 0

    def put(state, row):
        old = values.get(state)
        if old is not None:
            if old == row:
                return
            row = tuple(x | y for x, y in zip(old, row, strict=True))
            if row == old:
                return
        values[state] = row
        if state not in pending:
            pending.add(state)
            work.append(state)

    while work:
        steps += 1
        if steps > budget:
            raise Decline("envelope work")
        state = work.popleft()
        pending.remove(state)
        b = program[state[0]]
        before = values[state]
        try:
            h, m = advance(b, state, height)
        except Decline:
            # These are still reachable nodes. Only normal continuation is empty.
            # The precise solver will reject if it actually reaches one.
            continue
        if b.following is None and b.jump is None:
            continue
        row = tuple(alphabet.transfer(w, before) for w in b.prefix) + before[b.need :]
        fall = taken = True
        if b.condition is not None:
            x, neg = b.condition
            if x < 0:
                flag = before[(-1 - x) // 2]
            else:
                flag = alphabet.word(0, x)
            taken = bool(flag & alphabet.allowed[not neg])
            fall = bool(flag & alphabet.allowed[neg])
        if b.following is not None and fall:
            put((b.following, h, m), row)
        if b.jump and taken:
            for label in alphabet.destinations(alphabet.transfer(b.jump, before)):
                put((label, h, m), row)
    return values, steps


class Reduced(Sparse):
    """Keep only tests that discriminate possible words at their program point."""

    def __init__(self, program, entry=0, height=0, limit=1000000, upper_limit=None):
        super().__init__(program, entry, height, limit)
        self.alphabet = Alphabet(program)
        self.removed = self.rejected_guards = 0
        self.cutoff = False
        if upper_limit is None:
            upper_limit = 16 * len(program) + 256
        try:
            self.upper, self.upper_steps = envelope(
                program, self.alphabet, entry, height, upper_limit
            )
        except Decline:
            # Only a closed upper invariant justifies eliminating conditions.
            self.upper = None
            self.upper_steps = upper_limit
            self.cutoff = True

    def normalize(self, state, guard):
        if not guard or self.upper is None:
            return guard
        facts = self.upper[state]
        kept = []
        previous = None
        choices = 0
        for coord, value in guard:
            slot = coord // 2
            if slot != previous:
                choices = facts[slot]
                previous = slot
            valid = choices & self.alphabet.test(coord, value)
            if valid == 0:
                self.rejected_guards += 1
                return None
            if valid == choices:
                self.removed += 1
            else:
                kept.append((coord, value))
                choices = valid
        return tuple(kept)

    def stats(self):
        return {
            **super().stats(),
            "removed": self.removed,
            "impossible": self.rejected_guards,
            "upper_steps": self.upper_steps,
            "aborted": self.cutoff,
        }
