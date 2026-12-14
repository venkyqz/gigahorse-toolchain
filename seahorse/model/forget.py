"""Per-observation elimination of a branch that cannot affect that observation.

Only contract the *flow of a particular arrival*. An interior block may
still have independent incoming edges. Each arm keeps its own instruction
observations under its original condition.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, replace

from relational import Guarded, Relational
from semantics import Block, Decline, Edge, State, advance


def straight_successor(b):
    if b.op == 86 and b.jump and b.jump[0] > 0 and b.jump[1] >= 0:
        return b.jump[0] - 1
    if b.jump is None:
        return b.following
    return None


@dataclass(frozen=True)
class Fork:
    arms: tuple[Block | None, Block | None]
    dest: int
    common: Guarded

    def exit(self, s: State, head, initial):
        h, m = advance(head, s, initial)
        outcomes = set()
        for arm in self.arms:
            after = (h, m) if arm is None else advance(arm, (arm.pc, h, m), initial)
            outcomes.add(after)
        if len(outcomes) != 1:
            return None
        return (self.dest, *outcomes.pop())


def fork(program, b, mode):
    if b.op != 87 or not b.jump or b.jump[0] <= 0 or b.following is None:
        return None
    fall = b.following
    taken = b.jump[0] - 1
    if fall == taken or b.pc in (fall, taken):
        return None
    a, c = program[fall], program[taken]
    left, right = straight_successor(a), straight_successor(c)
    if left == taken:
        arms, end = (a, None), taken
    elif right == fall:
        arms, end = (None, c), fall
    elif left == right and left is not None and left not in (fall, taken):
        arms, end = (a, c), left
    else:
        return None
    stripped = replace(b, condition=None, jump=None)
    return Fork(arms, end, Guarded.compile(program, stripped, mode))


def selector(head, arm, j):
    if arm is None:
        return head.expr(2 * j), head.expr(2 * j + 1)

    def back(x):
        return head.expr(-x - 1) if x < 0 else x

    return back(arm.expr(2 * j)), back(arm.expr(2 * j + 1))


class Forget(Relational):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.forks = {
            b.pc: f
            for b in self.program.values()
            if (f := fork(self.program, b, self.mode)) is not None
        }
        self.exits = {}
        self.direct = set()
        self.constants = defaultdict(set)
        self.counts = Counter()

    def edge(self, s, t, k):
        self.direct.add(Edge(s, t, k))
        b = self.program[s[0]]
        f = self.forks.get(b.pc)
        if f is None:
            return super().edge(s, t, k)
        if s not in self.exits:
            try:
                self.exits[s] = f.exit(s, b, self.height)
            except Decline:
                self.exits[s] = None
        dest = self.exits[s]
        if dest is None:
            return super().edge(s, t, k)
        side = int(k is not None)
        arm = f.arms[side]
        if arm is not None:
            current = s, self.local_test(s, bool(side))
            assert current in self.reached
            self.direct.add(Edge(t, dest, arm.jump[0] if arm.jump else None))
            for u, i, v in arm.uses:
                x = b.expr(-1 - v) if v < 0 else v
                if x < 0:
                    self.request(current, (-1 - x) // 2, ("use", (u, i), None))
                else:
                    self.answer.uses.add((u, i, x))
            if arm.jump:
                tag, origin = arm.jump
                self.answer.transfers.add((arm.tail, tag, origin, dest[2], dest[1]))
        # The physical source observations above remain guarded. This edge
        # only transports observations asked beyond the join.
        super().edge(s, dest, None)

    def physical_edges(self):
        yield from self.direct

    def choices(self, s, guard, index):
        b = self.program[s[0]]
        f = self.forks[b.pc]
        rows = []
        for arm in f.arms:
            g = guard
            if arm is not None:
                g = self.compiled[arm.pc].substitute(guard, False, None)
            word = selector(b, arm, index) if index is not None else None
            rows.append((g, word))
        if rows[0] == rows[1]:
            self.counts["common_word" if index is not None else "common_guard"] += 1
            g, w = rows[0]
            if g is not None:
                residual = f.common.substitute(g, False, None)
                if residual is not None:
                    yield residual, w
            return
        self.counts["split_word" if index is not None else "split_guard"] += 1
        for take, (g, w) in enumerate(rows):
            if g is not None:
                residual = self.compiled[b.pc].substitute(
                    g, bool(take), b.jump[0] if take else None
                )
                if residual is not None:
                    yield residual, w

    def link(self, e, g):
        if self.exits.get(e.source) is None:
            return super().link(e, g)
        dst = e.dest, g
        for residual, _ in self.choices(e.source, g, None):
            src = e.source, residual
            if dst in self.flow[src]:
                continue
            self.flow[src].add(dst)
            self.ask(src)
            if src in self.reached:
                self.enable(src, dst)

    def pull(self, src, dst, i):
        s = src[0]
        if self.exits.get(s) is None:
            return super().pull(src, dst, i)
        for residual, term in self.choices(s, dst[1], i):
            q = s, residual
            x, y = term
            self.ask(q)
            if x < 0:
                self.request(q, (-1 - x) // 2, ("copy", (dst, i), y))
            elif q in self.reached:
                self.publish((dst, i), term)
            else:
                self.constants[q].add(((dst, i), term))

    def visit(self, q):
        super().visit(q)
        for cell, term in self.constants.pop(q, ()):
            self.publish(cell, term)

    def stats(self):
        return {
            **super().stats(),
            **self.counts,
            "forks": len(self.forks),
            "contracted": sum(d is not None for d in self.exits.values()),
        }
