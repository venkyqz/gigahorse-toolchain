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
    unresolved = []
    tried = 0
    for n in range(len(choices) + 1):
        for selected in combinations(choices, n):
            tried += 1
            engine = Sparse(program, preserve=frozenset(selected))
            try:
                r = engine.solve()
                if r.unresolved:
                    raise Decline("unresolved jump")
            except Decline as reason:
                # A coarser control relation may expose an ill-formed path.
                # Failure to certify a candidate is no proof it was insufficient.
                unresolved.append({"selected": list(selected), "reason": str(reason)})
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
                bound = min((len(u["selected"]) for u in unresolved), default=n + 1)
                return {
                    "choices": choices,
                    "tried": tried,
                    "minimum": {k: v for k, v in answer.items() if len(v) <= bound},
                    "sufficient": answer,
                    "unresolved": unresolved,
                }
    raise AssertionError("full selection was not reproduced")
