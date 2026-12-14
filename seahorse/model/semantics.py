"""Least fixed point of backward observations and forward projected stack relations.

One word has a control label and a producer. A block expression is a literal
(nonnegative field) or an incoming slot (-1-i). No call graph is supplied.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from itertools import pairwise
from pathlib import Path

ARITY = tuple(
    tuple(map(int, row.split()))
    for row in (Path(__file__).resolve().parents[1] / "arity.txt").read_text().splitlines()
)
Word = tuple[int, int]
State = tuple[int, int, int]  # block, height, maximum input demand along the prefix


class Decline(Exception):
    """The abstract semantics is undefined or the fixed point exceeded its budget."""


def ref(i):
    return -2 * i - 1, -2 * i - 2


@dataclass(frozen=True)
class Block:
    pc: int
    tail: int
    op: int
    need: int
    delta: int
    peak: int
    prefix: tuple[Word, ...]
    following: int | None
    jump: Word | None
    condition: tuple[int, bool] | None
    uses: tuple[tuple[int, int, int], ...]  # pc, operand, definition expression

    def expr(self, coord):
        i, kind = divmod(coord, 2)
        return self.prefix[i][kind] if i < len(self.prefix) else ref(i - self.delta)[kind]


class Program(dict):
    truth: dict[int, bool]
    polarity: dict[int, tuple[int, bool]]


def possible(program, producer, wanted):
    return program.truth.get(producer, wanted) == wanted


def blocks(code, *, predicates=False):
    pc = 0
    ops = []
    labels = set()
    while pc < len(code):
        op = code[pc]
        n = op - 95 if 96 <= op <= 127 else 0
        val = int.from_bytes(code[pc + 1 : pc + 1 + n].ljust(n, b"\0"), "big")
        if op == 91:
            labels.add(pc)
        ops.append((pc, op, val))
        pc += 1 + n
    leaders = (
        [0]
        + [
            i
            for i in range(1, len(ops))
            if ops[i][1] == 91
            or ops[i - 1][1] in (0, 86, 87, 243, 253, 254, 255)
            or ARITY[ops[i - 1][1]][0] < 0
        ]
        + [len(ops)]
    )
    result = Program()
    result.polarity = {}
    result.truth = {pc + 1: bool(v) for pc, o, v in ops if 95 <= o <= 127}
    for start, stop in pairwise(leaders):
        if start == stop:
            continue
        head = ops[start][0]
        stack = []
        reads = []
        condition = None
        parity = {}
        depth = peak = 0
        jump = None
        masked = False
        pc, op, _ = ops[start]
        for pc, op, val in ops[start:stop]:
            pop, push = ARITY[op]
            if pop < 0:
                break
            k = op - 127 if 128 <= op < 144 else op - 142 if 144 <= op < 160 else pop
            if len(stack) < k:
                extra = k - len(stack)
                stack.extend(ref(depth + i) for i in range(extra))
                depth += extra
            if 95 <= op <= 127:
                stack.insert(0, (val + 1 if val in labels else 0, pc + 1))
            elif 128 <= op < 144:
                stack.insert(0, stack[k - 1])
            elif 144 <= op < 160:
                stack[0], stack[k - 1] = stack[k - 1], stack[0]
            else:
                args = stack[:pop]
                del stack[:pop]
                reads.extend((pc, i, v[1]) for i, v in enumerate(args))
                if op in (86, 87):
                    jump = args[0]
                if predicates and op == 87:
                    condition = parity.get(args[1][1], (args[1][1], False))
                if op == 21:
                    x, neg = parity.get(args[0][1], (args[0][1], False))
                    parity[pc + 1] = x, not neg
                if push:
                    assert push == 1
                    tag = args[1][0] if op == 22 and masked else 0
                    stack.insert(0, (tag, pc + 1))
            masked = 97 <= op <= 127 and val & 65535 == 65535 and len(code) <= 65536
            peak = max(peak, len(stack) - depth)
        following = (
            ops[stop][0]
            if stop < len(ops) and op not in (0, 86, 243, 253, 254, 255) and ARITY[op][0] >= 0
            else None
        )
        result.polarity.update(parity)
        result[head] = Block(
            head,
            pc,
            op,
            depth,
            len(stack) - depth,
            peak,
            tuple(stack),
            following,
            jump,
            condition,
            tuple(reads),
        )
    return result


@dataclass
class Answer:
    transfers: set = field(
        default_factory=set
    )  # jump PC, target, origin, minimum input, resulting height
    uses: set = field(default_factory=set)
    outputs: set = field(default_factory=set)
    unresolved: set = field(default_factory=set)

    def jumps(self):
        return {(p, t - 1) for p, t, *_ in self.transfers if t > 0}


@dataclass(frozen=True)
class Edge:
    source: State
    dest: State
    guard: int | None


def start(entry, height):
    # Tags > 0 are JUMPDEST offsets + 1. Zero is unknown. Negative tags
    # name symbolic input destinations in the fragment interpretation.
    return (entry, height, 0), tuple((-1 - i, -1 - i) for i in range(height))


def advance(b, s, initial):
    _, h, m = s
    if ARITY[b.op][0] < 0:
        raise Decline("opcode")
    if h < b.need or h + b.peak > 1024:
        raise Decline("height")
    return h + b.delta, max(m, b.need + initial - h)


def observe(b, s, initial, answer, select, outputs, taken):
    h, m = advance(b, s, initial)
    for p, i, x in b.uses:
        for (origin,) in select((x,)):
            answer.uses.add((p, i, origin))
    if b.jump is None or not taken:
        return
    tag, producer = b.jump
    for value, origin in select((tag, producer)):
        if not value:
            answer.unresolved.add(b.tail)
        else:
            answer.transfers.add((b.tail, value, origin, m, h))
    # Joint query. Results belonging to one return are never paired across rows.
    if outputs and any(value < 0 for (value,) in select((tag,))):
        expr = (tag, producer, *(b.expr(2 * i + 1) for i in range(h)))
        for v, w, *row in select(expr):
            if v < 0:
                answer.outputs.add((b.tail, v, w, m, tuple(row)))


def reference(program, entry=0, height=0, limit=100000, outputs=False):
    """Explicit stack oracle. No fixed bound on visits to any one block."""
    root, seed = start(entry, height)
    pending = [(root, seed)]
    seen = set()
    control = set()
    answer = Answer()
    while pending:
        q = pending.pop()
        if q in seen:
            continue
        if len(seen) >= limit:
            raise Decline("states")
        seen.add(q)
        s, stack = q
        control.add((s, tuple(v for v, _ in stack)))
        b = program[s[0]]
        h, m = advance(b, s, height)

        def read(x, st=stack):
            if x >= 0:
                return x
            c = -x - 1
            return st[c // 2][c % 2]

        def select(expr, resolve=read):
            return {tuple(map(resolve, expr))}

        def enabled(taken, cond=b.condition, resolve=read):
            return cond is None or possible(program, resolve(cond[0]), taken != cond[1])

        observe(b, s, height, answer, select, outputs, enabled(True))
        if b.following is not None or b.jump:
            post = tuple((read(x), read(y)) for x, y in b.prefix) + stack[b.need :]
            if b.following is not None and enabled(False):
                pending.append(((b.following, h, m), post))
            if b.jump and enabled(True) and read(b.jump[0]) > 0:
                pending.append(((read(b.jump[0]) - 1, h, m), post))
    return answer, {"states": len(seen), "control_states": len(control)}
