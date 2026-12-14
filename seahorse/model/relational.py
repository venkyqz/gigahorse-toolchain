"""Bit-vector pullbacks for guarded EVM stack substitutions.

Two uses of a live word share its truth value. Different visits to a
definition introduce independent existential variables. Static definition
PCs remain data-flow observations and never stand for a dynamic identity.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from itertools import chain
from typing import Literal

from bands import Terms, canonical, shift
from deferred import positions
from semantics import Decline, Edge, advance
from sparse import Sparse

Mode = Literal["literal", "shared", "signed"]


@dataclass(frozen=True, slots=True)
class Query:
    zero: int
    nonzero: int
    labels: Terms

    def __len__(self):
        return (
            self.zero.bit_count()
            + self.nonzero.bit_count()
            + sum(m.bit_count() for _, m in self.labels)
        )


def key(z, n, labels):
    return Query(z, n, labels) if z or n or labels else ()


@dataclass(frozen=True, slots=True)
class Selector:
    """The transpose of a unary selector relation, grouped by displacement."""

    moves: Terms
    fresh: Terms
    fixed: Terms
    negated: int

    def pull(self, bits):
        mask = 0
        for d, dest in self.moves:
            mask |= shift(bits & dest, -d)
        return mask


def selectors(program, expressions, *, truth, mode):
    moves = []
    local = []
    fixed = []
    invert = 0
    for j, (x, reverse) in enumerate(expressions):
        if truth and mode == "signed" and x >= 0:
            x, neg = program.polarity.get(x, (x, False))
            reverse ^= neg
        if reverse:
            invert |= 1 << j
        if x < 0:
            i = (-1 - x) // 2
            moves.append((j - i, 1 << j))
        elif not truth:
            fixed.append((x, 1 << j))
        elif x in program.truth:
            fixed.append((int(program.truth[x]), 1 << j))
        else:
            local.append((x, 1 << j))
    return Selector(canonical(moves), canonical(local), canonical(fixed), invert)


@dataclass(frozen=True, slots=True)
class Guarded:
    """The last pseudo-slot denotes the terminator's condition or target."""

    stop: int
    delta: int
    tests: Selector
    targets: Selector
    conditional: bool
    stable: bool

    @classmethod
    def compile(cls, p, b, mode: Mode):
        tests = [(y, False) for _, y in b.prefix]
        tags = [(x, False) for x, _ in b.prefix]
        if b.condition is not None:
            tests.append(b.condition)
        if b.jump:
            tags.append((b.jump[0], False))
        return cls(
            len(b.prefix),
            b.delta,
            selectors(p, tests, truth=True, mode=mode),
            selectors(p, tags, truth=False, mode=mode),
            b.condition is not None,
            mode != "literal",
        )

    def substitute(self, guard, taken, target):
        z, n, labels = (guard.zero, guard.nonzero, guard.labels) if guard else (0, 0, ())
        cut = 1 << self.stop
        low = cut - 1
        # Positions below the explicit prefix travel by one common shift.
        old_z = shift(z & ~low, -self.delta)
        old_n = shift(n & ~low, -self.delta)
        z &= low
        n &= low
        if self.conditional:
            if taken:
                n |= cut
            else:
                z |= cut
        t = self.tests
        # Swap the two obligations in every position inverted by ISZERO.
        flip = (z ^ n) & t.negated
        z ^= flip
        n ^= flip
        for value, mask in t.fixed:
            if (z if value else n) & mask:
                return None
        # Fresh names are existentially eliminated here, after checking all
        # uses of that occurrence, including copies and the edge predicate.
        if self.stable and z and n and any(z & m and n & m for _, m in t.fresh):
            return None
        old_z |= t.pull(z)
        old_n |= t.pull(n)
        if self.stable and old_z & old_n:
            return None
        if not labels and target is None:
            return key(old_z, old_n, ())
        terms = dict(labels)
        if target is not None:
            terms.setdefault(target, 0)
        used = 0
        result = []
        for label, carry in sorted(terms.items()):
            # Keep the pseudo-slot separate from the first position of the suffix.
            local = (carry & low) | (cut if label == target else 0)
            if any(k != label and local & m for k, m in self.targets.fixed):
                return None
            source = shift(carry & ~low, -self.delta) | self.targets.pull(local)
            if source & used:
                return None
            if source:
                result.append((label, source))
            used |= source
        return key(old_z, old_n, tuple(result))


class Relational(Sparse):
    def __init__(self, program, *args, mode: Mode = "signed", **kwargs):
        if mode not in ("literal", "shared", "signed"):
            raise ValueError(mode)
        if any(b.op == 87 and b.condition is None for b in program.values()):
            raise ValueError("compile branch predicates first")
        super().__init__(program, *args, **kwargs)
        self.mode = mode
        self.carried = defaultdict(set)
        self.implicit_stops = set()
        self.compiled = {pc: Guarded.compile(program, b, mode) for pc, b in program.items()}

    def initial_matches(self, location):
        state, guard = location
        return state == self.root and (
            not guard or all(self.initial[i][0] == k for k, v in guard.labels for i in positions(v))
        )

    def local_test(self, state, taken):
        return self.compiled[state[0]].substitute((), taken, None)

    def predecessor_test(self, block, guard, target):
        if self.preserve is not None:
            raise ValueError("partial activation requires a separate proof")
        op = self.compiled[block.pc]
        return op.substitute(guard, target is not None, target)

    def send(self, action, word):
        if action[0] == "delivery":
            self.carried[action[1]].add(word[1] - 1)
            return
        super().send(action, word)

    def physical_edges(self):
        for group in self.incoming.values():
            yield from group

    def visit(self, q):
        super().visit(q)
        state, guard = q
        b = self.program[state[0]]
        if b.op == 87 and b.following is None and guard == self.local_test(state, False):
            self.implicit_stops.add(Edge(state, (-1, *advance(b, state, self.height)), None))

    def exclusions(self):
        """Project a conditional edge jointly with one surviving definition.

        Forget the slot only after taking the union across all heights and
        histories. A missing arm is never inferred from a partial analysis.
        """
        answer = self.solve()
        if answer.unresolved:
            raise Decline("unresolved")
        successors = defaultdict(set)
        sensitive = []
        for e in chain(self.physical_edges(), self.implicit_stops):
            block = self.program[e.source[0]]
            if block.op == 87:
                successors[block.tail].add(e.dest[0])
                sensitive.append(e)
        for e in sensitive:
            b = self.program[e.source[0]]
            if len(successors[b.tail]) < 2:
                continue
            port = b.tail, e.dest[0]
            guard = self.predecessor_test(b, (), e.guard)
            assert (e.source, guard) in self.reached
            for i in range(e.dest[1]):
                x = b.expr(2 * i + 1)
                if x < 0:
                    self.request((e.source, guard), (-1 - x) // 2, ("delivery", port, None))
                else:
                    self.carried[port].add(x - 1)
        self.solve()
        if answer.unresolved:
            raise Decline("unresolved")
        result = set()
        for pc, targets in successors.items():
            if len(targets) < 2:
                continue
            all_sources = set().union(*(self.carried[pc, t] for t in targets))
            for target in targets:
                if target >= 0:
                    result.update((pc, target, v) for v in all_sources - self.carried[pc, target])
        return result
