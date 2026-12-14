"""Exhaustive small-instance oracle for minimum sufficient guard placement."""

from __future__ import annotations

from itertools import combinations

from semantics import Decline
from sparse import Sparse


def decisions(program):
    return sorted(
        b.tail
        for b in program.values()
        if (b.jump and b.jump[0] < 0) or (b.condition and b.condition[0] < 0)
    )


def minimum(program, cap=10):
    """No Geth labels. Equality is relative to the full local summary semantics."""
    choices = decisions(program)
    if len(choices) > cap:
        raise Decline("selection size")
    reference = Sparse(program).solve()
    if reference.unresolved:
        raise Decline("unresolved reference")
    clients = {"cfg": lambda a: a.jumps(), "sources": lambda a: (a.jumps(), a.uses, a.transfers)}
    answer = {}
    tried = 0
    for n in range(len(choices) + 1):
        for selected in combinations(choices, n):
            tried += 1
            engine = Sparse(program, preserve=frozenset(selected))
            r = engine.solve()
            # An unresolved jump prevents a guarantee on the candidate.
            if r.unresolved:
                continue
            assert (
                reference.jumps() <= r.jumps()
                and reference.uses <= r.uses
                and reference.transfers <= r.transfers
            )
            for client, obs in clients.items():
                if client not in answer and obs(r) == obs(reference):
                    answer[client] = list(selected)
            if len(answer) == len(clients):
                return {"choices": choices, "tried": tried, "minimum": answer}
    raise AssertionError("full selection was not reproduced")
