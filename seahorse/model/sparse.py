"""Propagate individual requested words under a residual entry condition."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Hashable

from semantics import Answer, Decline, advance
from slices import Slices, branch, preimage


class Sparse(Slices):
    def __init__(self, *args, preserve=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.preserve = preserve
        self.reached = set()
        self.predecessors = defaultdict(set)
        self.slots = defaultdict(set)
        self.cells = defaultdict(set)
        self.watch = defaultdict(set)
        self.answer = Answer()
        self.failed = False

    def normalize(self, state, guard):
        return guard

    def local_test(self, state, taken) -> Hashable | None:
        return self.normalize(state, branch(self.program, self.program[state[0]], taken))

    def initial_matches(self, location):
        s, guard = location
        return s == self.root and all(i % 2 or self.initial[i // 2][0] == v for i, v in guard)

    def mark(self, q):
        if q not in self.reached:
            self.reached.add(q)
            self.pending.append(("reach", q))

    def predecessor_test(self, block, guard, target) -> Hashable | None:
        return preimage(
            self.program, block, guard, target, self.preserve is None or block.tail in self.preserve
        )

    def link(self, e, g):
        block = self.program[e.source[0]]
        pre = self.normalize(e.source, self.predecessor_test(block, g, e.guard))
        if pre is None:
            return
        src = e.source, pre
        dst = e.dest, g
        if dst in self.flow[src]:
            return
        self.flow[src].add(dst)
        self.ask(src)
        if src in self.reached:
            self.enable(src, dst)

    def enable(self, src, dst):
        if src in self.predecessors[dst]:
            return
        self.predecessors[dst].add(src)
        self.mark(dst)
        # A transfer back to this very location can demand another slot.
        # request() schedules every such new slot on the worklist.
        for i in tuple(self.slots[dst]):
            self.pull(src, dst, i)

    def publish(self, cell, word):
        if word not in self.cells[cell]:
            self.cells[cell].add(word)
            self.pending.append(("word", (cell, word)))

    def pull(self, src, dst, i):
        b = self.program[src[0][0]]
        x, y = b.expr(2 * i), b.expr(2 * i + 1)
        if x >= 0:
            self.publish((dst, i), (x, y))
        else:
            self.request(src, (-1 - x) // 2, ("copy", (dst, i), y))

    def request(self, q, i, action):
        key = q, i
        if action in self.watch[key]:
            return
        self.watch[key].add(action)
        if i not in self.slots[q]:
            self.slots[q].add(i)
            self.pending.append(("slot", key))
        for w in tuple(self.cells[key]):
            self.send(action, w)

    def send(self, action, word):
        kind, where, expr = action
        k, x = word
        if kind == "copy":
            self.publish(where, (k, x if expr < 0 else expr))
        elif kind == "use":
            self.answer.uses.add((*where, x))
        else:
            b = self.program[where[0]]
            h, m = advance(b, where, self.height)
            if not k:
                self.answer.unresolved.add(b.tail)
            else:
                self.answer.transfers.add((b.tail, k, x if expr < 0 else expr, m, h))
            if k > 0:
                self.edge(where, (k - 1, h, m), k)

    def visit(self, q):
        s, g = q
        b = self.program[s[0]]
        h, m = advance(b, s, self.height)
        taken = self.local_test(s, True)
        fall = self.local_test(s, False)
        if not g:
            for test in (taken, fall):
                if test:
                    self.ask((s, test))
            for pc, i, x in b.uses:
                if x >= 0:
                    self.answer.uses.add((pc, i, x))
                else:
                    self.request(q, (-1 - x) // 2, ("use", (pc, i), None))
        if g == fall and b.following is not None:
            self.edge(s, (b.following, h, m), None)
        if g == taken and b.jump:
            tag, y = b.jump
            action = "route", s, y
            if tag >= 0:
                self.send(action, (tag, y))
            else:
                self.request(q, (-1 - tag) // 2, action)
        for dst in self.flow[q]:
            self.enable(q, dst)

    def solve(self):
        if self.failed:
            raise Decline("incomplete prior solve")
        # A dequeued item can fail midway through a transfer. In that case
        # the instance can never certify the absence of any successor.
        self.failed = True
        self.ask((self.root, ()))
        while self.pending:
            self.steps += 1
            if self.steps > self.limit:
                raise Decline("sparse work")
            kind, q = self.pending.popleft()
            if kind == "demand":
                s, g = q
                if self.initial_matches(q):
                    self.mark(q)
                for e in self.incoming[s]:
                    self.link(e, g)
            elif kind == "reach":
                self.visit(q)
            elif kind == "slot":
                location, i = q
                if self.initial_matches(location):
                    self.publish(q, self.initial[i])
                for src in self.predecessors[location]:
                    self.pull(src, location, i)
            else:
                cell, word = q
                for action in tuple(self.watch[cell]):
                    self.send(action, word)
        self.failed = False
        return self.answer

    def stats(self):
        return {
            "points": sum(not g for _, g in self.reached),
            "guards": sum(map(len, self.demand.values())),
            "reachable_guards": len(self.reached),
            "work": self.steps,
            "requested_slots": sum(map(len, self.slots.values())),
            "all_slots": sum(s[1] for s, g in self.reached),
            "facts": sum(map(len, self.cells.values())),
            "max_guard": max((len(g) for gs in self.demand.values() for g in gs), default=0),
        }
