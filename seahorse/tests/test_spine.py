"""A late edge must update the shared view without mutating earlier suffixes."""

from __future__ import annotations

import random
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "model"))
from deferred import Transfer
from spine import EMPTY, Compiled, Incremental, Spine


class Effects(unittest.TestCase):
    def test_high_watermark_can_have_zero_effective_prefix(self):
        # SWAP16, SWAP16 touches seventeen words and restores them.
        op = Compiled.of(Transfer(tuple(range(18)), 0))
        self.assertEqual((op.drop, op.inspect, len(op.prefix)), (0, 0, 0))

    def test_copy_can_read_a_shared_tail(self):
        dup = Transfer((15, *range(17)), 1)
        engine = Spine({0: dup})
        row = engine.cons(15, frozenset((-7,)), EMPTY)
        out = engine.apply(0, row)
        self.assertEqual(dict(out.entries()), {0: {-7}, 16: {-7}})
        self.assertEqual(engine.compiled[0].drop, 0)
        self.assertIs(out.rest().head, row.head)

    def test_clipped_suffix_never_returns(self):
        s = Spine({0: Transfer((-4,), 1, 3), 1: Transfer((), -1, 3)}, (-4,))
        r = s.cons(0, frozenset((-5,)), s.cons(2, frozenset((-6,)), EMPTY))
        first = s.apply(0, r)
        second = s.apply(1, first)
        self.assertEqual(dict(r.entries()), {0: {-5}, 2: {-6}})
        self.assertEqual(dict(second.entries()), {0: {-5}})

    def test_reconverging_prefixes_share_deep_tail(self):
        s = Spine({0: Transfer((), 0, 5)})
        tail = s.cons(4, frozenset((-2,)), EMPTY)
        a = s.cons(0, frozenset((-3,)), tail)
        b = s.cons(0, frozenset((-4,)), tail)
        c = s.join(a, b)
        self.assertEqual(c.rest(), tail)
        self.assertEqual(s.stats["comparisons"], 1)
        self.assertIs(s.join(c, a), c)

    def test_random_fixed_points(self):
        rng = random.Random(5095)
        for _ in range(30):
            maps = {}
            for b in range(9):
                n = rng.randrange(6)
                maps[b] = Transfer(
                    tuple(rng.choice((None, -1, -2, -3, 0, 1, 2, 3, 4, 5, 9)) for _ in range(n)),
                    rng.randrange(-2, n + 1),
                    6,
                )
            s = Incremental(maps, (-1,))
            for q in maps:
                s.reach(q, q)
            edges = set()
            actual = {q: [set() for _ in range(6)] for q in maps}
            for epoch in range(4):
                for _ in range(5):
                    p, q = rng.randrange(9), rng.randrange(9)
                    edges.add((p, q))
                    s.connect(p, q)
                if epoch:
                    s.enable(-epoch)
                s.flush()
                more = True
                while more:
                    more = False
                    for p, q in edges:
                        for i in range(6):
                            x = maps[p].select(i)
                            if x is None or x >= 6:
                                continue
                            v = actual[p][x] if x >= 0 else ({x} if x in s.selected else set())
                            if not v <= actual[q][i]:
                                actual[q][i].update(v)
                                more = True
                for q in maps:
                    self.assertEqual(
                        dict(s.roots[q].entries()), {i: v for i, v in enumerate(actual[q]) if v}
                    )

    def test_second_predecessor_arrives_late(self):
        maps = {
            0: Transfer((-3,), 1, 6),
            1: Transfer((-4,), 1, 6),
            2: Transfer((0, 0), 1, 6),
            3: Transfer((), 0, 6),
        }
        s = Incremental(maps, (-3, -4))
        for b in maps:
            s.reach(b, b)
        s.connect(0, 2)
        s.connect(2, 3)
        s.flush()
        self.assertEqual(dict(s.roots[3].entries()), {0: {-3}, 1: {-3}})
        s.connect(1, 2)
        s.flush()
        self.assertEqual(dict(s.roots[3].entries()), {0: {-3, -4}, 1: {-3, -4}})
        self.assertEqual(s.occupied[3], 3)

    def test_no_new_fact_if_every_change_was_consumed(self):
        s = Incremental(
            {0: Transfer((-1,), 1, 6), 1: Transfer((), -1, 6), 2: Transfer((), 0, 6)}, (-1,)
        )
        for b in range(3):
            s.reach(b, b)
        s.connect(0, 1)
        s.connect(1, 2)
        s.flush()
        self.assertEqual(s.roots[2], EMPTY)
        self.assertEqual(s.stats["applications"], 1)

    def test_subscription_drives_late_jump_and_preserves_untracked_outputs(self):
        maps = {0: Transfer((-7, -8), 2, 5), 1: Transfer((1, 0), 0, 5), 2: Transfer((), 0, 5)}
        s = Incremental(maps, (-7,))
        s.reach("entry", 0)
        s.reach("jump", 1)
        s.connect("entry", "jump")
        self.assertEqual(s.project("entry", 3, output=True), {0: {-7}, 1: {-8}})
        self.assertEqual(s.project("entry", 3, output=True, tracked=True), {0: {-7}})
        s.watch("jump", 3)
        self.assertEqual(s.changes(), {"jump": 1})
        self.assertEqual(s.project("jump", 3), {0: {-7}})
        s.reach("late", 2)
        s.watch("late", 3)
        s.connect("jump", "late")
        self.assertEqual(s.changes(), {"late": 2})
        s.enable(-8)
        self.assertEqual(s.changes(), {"jump": 2, "late": 1})
        self.assertEqual(s.project("late", 3), {0: {-8}, 1: {-7}})
        self.assertFalse(s.changes())
