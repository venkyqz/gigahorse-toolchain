"""A stack of word sets per residual control condition, built before CFG closure."""

from __future__ import annotations

from collections import defaultdict, deque

from semantics import Answer, Decline, Edge, State, advance, possible, start

Guard = tuple[tuple[int, int], ...]
Location = tuple[State, Guard]


def branch(program, b, taken):
    if b.condition is None:
        return ()
    x, neg = b.condition
    wanted = taken != neg
    if x >= 0:
        return () if possible(program, x, wanted) else None
    return ((-1 - x, int(wanted)),)


def preimage(program, b, condition, expected, carry=True):
    """Even fields test a destination, odd fields ask whether a branch is possible."""
    local = branch(program, b, expected is not None) if carry else ()
    if local is None:
        return None
    terms = set(local)
    targets = {}
    tests = [(c & 1, b.expr(c), v) for c, v in condition]
    if expected is not None and carry:
        tests.append((0, b.jump[0], expected))
    for kind, x, v in tests:
        if x >= 0:
            if (not kind and x != v) or (kind and not possible(program, x, v)):
                return None
        else:
            i = -1 - x
            assert i % 2 == kind
            if not kind and targets.setdefault(i, v) != v:
                return None
            terms.add((i, v))
    return tuple(sorted(terms))


def image(x, y, stack):
    # Word transformation is either fresh, a copy, or a masked label with a fresh producer.
    if x >= 0:
        assert y >= 0
        return frozenset(((x, y),))
    i = (-1 - x) // 2
    if y < 0:
        assert y == x - 1
        return stack[i]
    return frozenset((tag, y) for tag, _ in stack[i])


class Slices:
    def __init__(self, program, entry=0, height=0, limit=200000):
        self.program = program
        self.root, self.initial = start(entry, height)
        self.height = height
        self.limit = limit
        self.demand = defaultdict(set)
        self.incoming = defaultdict(set)
        self.flow = defaultdict(set)
        self.values = {}
        self.pending = deque()
        self.dirty = set()
        self.rejected = 0
        self.steps = 0

    def ask(self, q):
        point, g = q
        if g in self.demand[point]:
            return
        self.demand[point].add(g)
        self.pending.append(("demand", q))

    def put(self, q, row):
        prior = self.values.get(q)
        if prior is not None:
            if all(x <= y for x, y in zip(row, prior, strict=True)):
                return
            row = tuple(x | y for x, y in zip(row, prior, strict=True))
        self.values[q] = row
        if q not in self.dirty:
            self.dirty.add(q)
            self.pending.append(("flow", q))

    def link(self, e, g):
        b = self.program[e.source[0]]
        pre = preimage(self.program, b, g, e.guard)
        if pre is None:
            self.rejected += 1
            return
        src = e.source, pre
        dst = e.dest, g
        if dst in self.flow[src]:
            return
        self.flow[src].add(dst)
        self.ask(src)
        if src in self.values:
            self.put(dst, self.after(b, self.values[src]))

    @staticmethod
    def after(b, stack):
        return tuple(image(x, y, stack) for x, y in b.prefix) + stack[b.need :]

    def edge(self, s, t, k):
        e = Edge(s, t, k)
        if e in self.incoming[t]:
            return
        self.incoming[t].add(e)
        self.ask((t, ()))
        for g in tuple(self.demand[t]):
            self.link(e, g)

    def solve(self):
        self.ask((self.root, ()))
        while self.pending:
            self.steps += 1
            if self.steps > self.limit:
                raise Decline("slice work")
            event, q = self.pending.popleft()
            s, g = q
            b = self.program[s[0]]
            if event == "demand":
                if s == self.root and all(
                    (i % 2 == 1 or self.initial[i // 2][0] == v) for i, v in g
                ):
                    self.put(q, tuple(frozenset((x,)) for x in self.initial))
                for e in self.incoming[s]:
                    self.link(e, g)
                continue
            self.dirty.remove(q)
            stack = self.values[q]
            h, m = advance(b, s, self.height)
            taken = branch(self.program, b, True)
            fall = branch(self.program, b, False)
            if not g:
                for test in (taken, fall):
                    if test:
                        self.ask((s, test))
            if g == fall and b.following is not None:
                self.edge(s, (b.following, h, m), None)
            if g == taken and b.jump:
                for k, _ in image(b.jump[0], b.jump[1], stack):
                    if k > 0:
                        self.edge(s, (k - 1, h, m), k)
            if self.flow[q]:
                row = self.after(b, stack)
                for dst in self.flow[q]:
                    self.put(dst, row)
        return self.readout()

    def route_values(self, s, b, stack):
        return self.values.get((s, branch(self.program, b, True)))

    def readout(self):
        answer = Answer()
        for (s, g), stack in self.values.items():
            if g:
                continue
            b = self.program[s[0]]
            h, m = advance(b, s, self.height)
            for pc, i, x in b.uses:
                if x < 0:
                    answer.uses.update((pc, i, y) for _, y in stack[(-1 - x) // 2])
                else:
                    answer.uses.add((pc, i, x))
            route = self.route_values(s, b, stack)
            if b.jump and route is not None:
                for k, origin in image(b.jump[0], b.jump[1], route):
                    if not k:
                        answer.unresolved.add(b.tail)
                    else:
                        answer.transfers.add((b.tail, k, origin, m, h))
        return answer

    def stats(self):
        return {
            "points": sum(not g for _, g in self.values),
            "edges": sum(map(len, self.incoming.values())),
            "guards": sum(map(len, self.demand.values())),
            "reachable_guards": len(self.values),
            "links": sum(map(len, self.flow.values())),
            "rejected": self.rejected,
            "work": self.steps,
            "max_guard": max((len(g) for gs in self.demand.values() for g in gs), default=0),
        }


class Independent(Slices):
    """Same predicate summaries, but test feasibility after marginalizing the stack."""

    def feasible(self, b, stack, taken):
        condition = branch(self.program, b, taken)
        if condition is None:
            return False
        return all(
            any(possible(self.program, v, want) for _, v in stack[c // 2]) for c, want in condition
        )

    def route_values(self, s, b, stack):
        return stack if self.feasible(b, stack, True) else None

    def solve(self):
        self.put((self.root, ()), tuple(frozenset((x,)) for x in self.initial))
        while self.pending:
            self.steps += 1
            if self.steps > self.limit:
                raise Decline("marginal work")
            _, q = self.pending.popleft()
            self.dirty.remove(q)
            state, _ = q
            block = self.program[state[0]]
            h, m = advance(block, state, self.height)
            before = self.values[q]
            out = self.after(block, before)
            if block.following is not None and self.feasible(block, before, False):
                self.put(((block.following, h, m), ()), out)
            if block.jump and self.feasible(block, before, True):
                for tag, _ in image(block.jump[0], block.jump[1], before):
                    if tag > 0:
                        self.put(((tag - 1, h, m), ()), out)
        return self.readout()
