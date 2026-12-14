"""Offline projection of upstream TAC operands to bytecode definitions.

Only standard output tables and direct observations of upstream relations are
read. The bounded call string is an evaluator setting, not a solver input.
"""

from __future__ import annotations

import sys
from collections import Counter, defaultdict, deque
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.opcodes import BYTECODES


def rows(out, name):
    with (out / (name + ".csv")).open() as f:
        for row in f:
            yield row.rstrip("\n").split("\t")


def decode(raw):
    pc = 0
    while pc < len(raw):
        op = raw[pc]
        if op in BYTECODES:
            yield pc, BYTECODES[op]
        pc += 1 + (op - 95 if 96 <= op <= 127 else 0)


def unique(pairs):
    result = {}
    for key, value in pairs:
        if result.setdefault(key, value) != value:
            result[key] = None
    return result


def solve(graph, leaf, bad):
    """Propagate sources and missing-data flags through cyclic copy chains."""
    prev = defaultdict(set)
    for key, links in graph.items():
        for p in links:
            prev[p].add(key)
    known = {k: {v} for k, v in leaf.items()}
    queue = deque(k for k in known if k in prev)
    while queue:
        k = queue.popleft()
        for waiter in prev[k]:
            origins = known.setdefault(waiter, set())
            size = len(origins)
            origins.update(known[k])
            if len(origins) > size:
                queue.append(waiter)
    bad.update(k for k in graph if k not in known)
    queue = deque(bad)
    while queue:
        for parent in prev[queue.popleft()]:
            if parent not in bad:
                bad.add(parent)
                queue.append(parent)
    return known, bad


class Projection:
    def __init__(self, raw, out):
        self.code = dict(decode(raw))
        self.ops = unique(rows(out, "TAC_Op"))
        self.ir = unique(rows(out, "IRStatement_Opcode"))
        self.at = defaultdict(set)
        links = list(rows(out, "TAC_Statement_OriginalStatement"))
        self.pc = unique((s, int(p, 16)) for s, p in links)
        for s, p in links:
            self.at[int(p, 16)].add(s)
        self.uses = defaultdict(set)
        for s, v, i in rows(out, "TAC_Use"):
            self.uses[s, int(i)].add(v)
        self.defs = unique((v, (s, int(i))) for s, v, i in rows(out, "TAC_Def"))
        self.forms = unique((v, (f, int(i))) for f, v, i in rows(out, "FormalArgs"))
        self.outs = unique((v, (b, int(i))) for b, v, i in rows(out, "ActualReturnArgs"))
        self.tails = unique(rows(out, "IRBasicBlock_Tail"))
        self.calls = unique(rows(out, "IRFunctionCall"))
        self.callers = defaultdict(set)
        for b, f in rows(out, "IRFunctionCall"):
            self.callers[f].add(b)
        self.returning = unique(((b, f), k) for b, f, k in rows(out, "IRFunctionCallReturn"))
        self.ret = defaultdict(set)
        for f, b in rows(out, "IRFunction_Return"):
            self.ret[f].add(b)

    def operand(self, s, i):
        values = self.uses[s, i]
        if len(values) != 1:
            raise ValueError
        return next(iter(values))

    def mapped(self, s):
        p = self.pc.get(s)
        if p not in self.code or self.ir.get(s) != self.ops.get(s):
            raise ValueError
        op = self.ops[s]
        if op != self.code[p].name and not (
            self.code[p].name == "JUMP" and op in ("CALLPRIVATE", "RETURNPRIVATE")
        ):
            raise ValueError
        return p

    def argument(self, b, f, i):
        s = self.tails.get(b)
        if self.calls.get(b) != f or self.ops.get(s) != "CALLPRIVATE":
            raise ValueError
        self.mapped(s)
        return self.operand(s, i + 1)

    def step(self, var, ctx):
        if var in self.forms:
            if var in self.defs or not self.forms[var]:
                raise ValueError
            f, i = self.forms[var]
            if ctx and ctx[0][1] == f:
                return {(self.argument(ctx[0][0], f, i), ctx[1:])}
            return {(self.argument(b, f, i), ()) for b in self.callers[f]}
        if not self.defs.get(var):
            raise ValueError
        s, i = self.defs[var]
        op = self.ops.get(s)
        if op == "PHI":
            return {(x, ctx) for x in self.uses[s, -1]}
        if op == "CALLPRIVATE":
            if not self.outs.get(var):
                raise ValueError
            b, j = self.outs[var]
            f = self.calls.get(b)
            if j != i or not f or self.tails.get(b) != s or not self.returning.get((b, f)):
                raise ValueError
            self.mapped(s)
            callee = ((b, f), *ctx)[:8]
            children = set()
            for r in self.ret[f]:
                tail = self.tails.get(r)
                if self.ops.get(tail) != "RETURNPRIVATE":
                    raise ValueError
                self.mapped(tail)
                children.add((self.operand(tail, i + 1), callee))
            return children
        pc = self.pc.get(s)
        if pc not in self.code:
            raise ValueError
        raw = self.code[pc]
        if raw.name != self.ir.get(s):
            raise ValueError
        if op in ("MOV", "MOV2"):
            if not raw.name.startswith("DUP" if op == "MOV" else "SWAP"):
                raise ValueError
            return {(self.operand(s, i), ctx)}
        if i != 0 or raw.push != 1:
            raise ValueError
        if op != raw.name and not (
            op == "CONST" and (raw.name.startswith("PUSH") or raw.name == "PC")
        ):
            raise ValueError
        return pc

    def query(self):
        roots = {}
        gaps = Counter()
        for pc, op in self.code.items():
            if not op.pop or op.name.startswith(("DUP", "SWAP")):
                continue
            uses = self.at.get(pc)
            if not uses:
                gaps["unmapped"] += op.pop
                continue
            try:
                if any(self.mapped(s) != pc for s in uses):
                    raise ValueError
            except ValueError:
                gaps["unaligned"] += op.pop
                continue
            for i in range(op.pop):
                try:
                    roots[pc, i] = {(self.operand(s, i), ()) for s in uses}
                except ValueError:
                    gaps["no_operand"] += 1
        pending = [s for states in roots.values() for s in states]
        visited = set()
        leaf = {}
        graph = {}
        bad = set()
        while pending:
            k = pending.pop()
            if k in visited:
                continue
            if len(visited) >= 200000:
                gaps["budget"] += len(roots)
                return [], gaps
            visited.add(k)
            try:
                val = self.step(*k)
            except ValueError:
                bad.add(k)
                continue
            if isinstance(val, int):
                leaf[k] = val
            elif val:
                graph[k] = val
                pending.extend(val - visited)
            else:
                bad.add(k)
        resolved, bad = solve(graph, leaf, bad)
        result = []
        for (pc, i), vs in roots.items():
            if any(v in bad or v not in resolved for v in vs):
                gaps["unresolved"] += 1
                continue
            result.extend((pc, i, d) for d in set().union(*(resolved[v] for v in vs)))
        return sorted(result), gaps
