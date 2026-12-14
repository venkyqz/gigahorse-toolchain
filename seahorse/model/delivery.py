"""Reconstruct direct DU from a complete graph and sparse transfer exceptions.

This client of the finite semantics has no context or entry-height key. Its
inputs are the *complete* reachable edge set and the negative deliveries
from the same semantics. Missing information is never a negative proof.
"""

from __future__ import annotations

from collections import defaultdict, deque


def reconstruct(program, edges, excluded, indexed, *, entry=0):
    successors = defaultdict(set)
    for p, t in edges:
        successors[p].add(t)
    reached = {entry}
    search = [entry]
    while search:
        for t in successors[search.pop()]:
            if t not in reached:
                reached.add(t)
                search.append(t)

    reads = defaultdict(set)
    moves = defaultdict(set)
    result = set()
    delivered = set()
    pending = deque()

    def deliver(b, i, d):
        if not 0 <= i < 1024:
            raise ValueError("invalid transfer support or height")
        for dest in successors[b.pc]:
            if (b.tail, dest, d) in excluded or (b.tail, dest, i, d) in indexed:
                continue
            item = dest, i, d
            if item not in delivered:
                delivered.add(item)
                pending.append(item)

    # All local definitions and uses have a witness in each reachable block.
    for pc in reached:
        b = program[pc]
        for u, i, x in b.uses:
            if x < 0:
                reads[pc, (-x - 1) // 2].add((u, i))
            else:
                result.add((u, i, x - 1))
        for i, (_, y) in enumerate(b.prefix):
            if y < 0:
                moves[pc, (-y - 1) // 2].add(i)
            else:
                deliver(b, i, y - 1)

    while pending:
        pc, j, d = pending.popleft()
        b = program[pc]
        for u, i in reads.get((pc, j), ()):
            result.add((u, i, d))
        for i in moves.get((pc, j), ()):
            deliver(b, i, d)
        if j >= b.need:
            deliver(b, j + b.delta, d)
    return result, delivered
