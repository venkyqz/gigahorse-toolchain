from __future__ import annotations

import random
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "model"))
from deferred import Deferred, Transfer


def explicit(maps, edges, local):
    cells = {(q, i): set() for q, t in maps.items() for i in range(t.width)}
    changed = True
    while changed:
        changed = False
        for p, q in edges:
            t = maps[p]
            for i in range(t.width):
                x = t.select(i)
                if x is None:
                    continue
                if x < 0:
                    v = {x} if local[p] >> i & 1 else set()
                else:
                    v = cells.get((p, x), set())
                target = cells[q, i]
                if not v <= target:
                    target.update(v)
                    changed = True
    return cells


class Streaming(unittest.TestCase):
    def test_late_third_value_changes_answer_but_not_conflict(self):
        transfers = {i: Transfer((-i,), 1) for i in (1, 2, 3)}
        transfers.update({4: Transfer((), 0), 5: Transfer((0, 0), 1)})
        engine = Deferred(transfers, [-1, -2, -3])
        engine.connect(4, 5)
        engine.connect(5, 4)
        for i in (1, 2, 3):
            engine.connect(i, 4)
            self.assertEqual(engine.lookup(5, 1), set(range(-i, 0)))
            self.assertEqual(bool(engine.conflicts[5] & 2), i > 1)

    def test_diamond_reconverges_with_one_producer(self):
        e = Deferred({i: Transfer((), 0) for i in range(1, 4)} | {0: Transfer((-1,), 1)})
        for p, q in ((0, 1), (0, 2), (1, 3), (2, 3)):
            e.connect(p, q)
        self.assertEqual(e.lookup(3, 0), set())
        e.enable(0, 1)
        self.assertEqual(e.lookup(3, 0), {-1})
        self.assertFalse(e.conflicts[3])

    def test_streams_agree_with_explicit_sets(self):
        rng = random.Random(231)
        for _ in range(24):
            maps = {}
            for q in range(7):
                n = rng.randrange(5)
                maps[q] = Transfer(
                    tuple(rng.choice((None, -1, -2, -3, 0, 1, 2, 3, 4)) for _ in range(n)),
                    rng.randrange(-2, n + 1),
                    5,
                )
            e = Deferred(maps, [-1, -2])
            edges = set()
            for epoch in range(5):
                for _ in range(4):
                    edge = rng.randrange(7), rng.randrange(7)
                    e.connect(*edge)
                    edges.add(edge)
                if epoch == 2:
                    for q, t in maps.items():
                        e.enable(q, t.local({-3}))
                e.flush()
                for (q, i), v in explicit(maps, edges, e.local).items():
                    self.assertEqual(e.lookup(q, i), v)
                    self.assertEqual((e.conflicts[q] >> i) & 1, len(v) > 1)
