"""Optional joint data observations on the saturated control-obligation graph."""

from collections import defaultdict, deque

from semantics import Decline


def together(engine, location, expressions, limit=100000):
    """Answer an ordered tuple of label and definition expressions over one arriving stack."""
    if location not in engine.reached:
        return set()
    work = deque()
    known = set()
    subscribers = defaultdict(set)
    answers = defaultdict(set)

    def request(q, terms):
        indices = tuple(sorted({-1 - x for x in terms if x < 0}))
        key = q, indices
        if key not in known:
            known.add(key)
            work.append(("request", key))
        return key

    def expand(key, terms, values):
        mapping = dict(zip(key[1], values, strict=True))
        return tuple(x if x >= 0 else mapping[-1 - x] for x in terms)

    def add(key, row):
        if row not in answers[key]:
            answers[key].add(row)
            work.append(("row", (key, row)))

    goal = request(location, expressions)
    steps = 0
    while work:
        steps += 1
        if steps > limit:
            raise Decline("joint work")
        event, value = work.popleft()
        if event == "request":
            q, indices = value
            point, g = q
            if point == engine.root and all(i % 2 or engine.initial[i // 2][0] == v for i, v in g):
                add(value, tuple(engine.initial[i // 2][i % 2] for i in indices))
            for src in engine.predecessors[q]:
                b = engine.program[src[0][0]]
                terms = tuple(b.expr(i) for i in indices)
                if all(x >= 0 for x in terms):
                    add(value, terms)
                    continue
                key = request(src, terms)
                subscribers[key].add((value, terms))
                for row in answers[key]:
                    add(value, expand(key, terms, row))
        else:
            key, row = value
            for target, terms in subscribers[key]:
                add(target, expand(key, terms, row))
    return {expand(goal, expressions, row) for row in answers[goal]}


def external_outputs(engine):
    """Only symbolic external exits request full result vectors."""
    results = set()
    for s, g in engine.reached:
        if g:
            continue
        b = engine.program[s[0]]
        if b.jump is None or b.jump[0] >= 0:
            continue
        # The producer may have changed since this external number was supplied.
        # A conditional jump consumes the destination only on the taken edge.
        test = engine.local_test(s, True)
        if test is None:
            continue
        q = s, test
        source = (-b.jump[0] - 1) // 2
        if not any(tag < 0 for tag, _ in engine.cells.get((q, source), ())):
            continue
        h = s[1] + b.delta
        m = max(s[2], b.need + engine.height - s[1])
        expr = (*b.jump, *(b.expr(2 * i + 1) for i in range(h)))
        for tag, origin, *vector in together(engine, q, expr):
            if tag < 0:
                results.add((b.tail, tag, origin, m, tuple(vector)))
    return results
