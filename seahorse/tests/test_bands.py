from __future__ import annotations

import itertools
import random
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "model"))
from bands import Summary
from deferred import Transfer


def explicit(t, words, active):
    output = {}
    for i in range(t.width):
        origin = t.select(i)
        if origin is None:
            continue
        if origin < 0:
            if origin in active:
                output[origin] = output.get(origin, 0) | (1 << i)
        else:
            for v, bits in words.items():
                if bits >> origin & 1:
                    output[v] = output.get(v, 0) | (1 << i)
    return output


class Compressed(unittest.TestCase):
    def test_random_substitutions_and_joins(self):
        rng = random.Random(631)
        for width in (1, 3, 8, 71):

            def transfer(w=width):
                n = rng.randrange(w + 1)
                choices = (None, -1, -2, -3, *range(w + 3))
                return Transfer(
                    tuple(rng.choice(choices) for _ in range(n)), rng.randrange(-w, n + 1), w
                )

            for _ in range(45):
                s, t, u = transfer(), transfer(), transfer()
                a, b, c = map(Summary.compile, (s, t, u))
                stack = {-i: rng.getrandbits(width) for i in (2, 3, 5)}
                active = {-1, -2}
                first = explicit(s, stack, active)
                second = explicit(t, stack, active)
                self.assertEqual(first, a.instantiate(stack, active))
                self.assertEqual(a.compose(Summary.identity(width)), a)
                self.assertEqual(
                    b.compose(a).instantiate(stack, active), explicit(t, first, active)
                )
                self.assertEqual(
                    a.join(b).instantiate(stack, active),
                    {k: first.get(k, 0) | second.get(k, 0) for k in first.keys() | second.keys()},
                )
                self.assertEqual(c.compose(b.compose(a)), c.compose(b).compose(a))
                self.assertEqual(c.compose(a.join(b)), c.compose(a).join(c.compose(b)))
                self.assertEqual(a.join(b).compose(c), a.compose(c).join(b.compose(c)))
                query = rng.getrandbits(width)
                self.assertEqual(b.compose(a).pull(query), a.pull(b.pull(query)))
                self.assertEqual(
                    a.restricted(query).instantiate(stack, active),
                    {k: v & query for k, v in first.items() if v & query},
                )
                for v in stack.values():
                    self.assertEqual(bool(a.image(v) & query), bool(a.pull(query) & v))

    def test_intermediate_clipping_cannot_be_cancelled(self):
        push = Summary.compile(Transfer((-1,), 1, 3))
        pop = Summary.compile(Transfer((), -1, 3))
        self.assertEqual(pop.compose(push).moves, ((0, 3),))
        self.assertNotEqual(pop.compose(push), Summary.identity(3))

    def test_cross_binding_is_not_join(self):
        a = Summary.compile(Transfer((0,), 0, 2))
        b = Summary.compile(Transfer((1, 0), 0, 2))
        x, y = {-1: 1}, {-2: 2}
        self.assertEqual(a.instantiate(x, set()), {-1: 1})
        self.assertEqual(b.instantiate(y, set()), {-2: 1})
        self.assertEqual(a.join(b).instantiate(x | y, set()), {-1: 3, -2: 3})

    def test_dense_relation_still_closes(self):
        basis = [
            Summary.compile(Transfer((x, y), 0, 2))
            for x, y in itertools.product(range(2), repeat=2)
        ]
        all_slots = basis[0]
        for s in basis:
            all_slots = all_slots.join(s)
        self.assertEqual(all_slots.image(1), 3)
        self.assertEqual(all_slots.compose(all_slots), all_slots)

    def test_fusion_never_adds_movement_terms(self):
        a = Summary.compile(Transfer((1, 0, 1, -3), 1, 6))
        b = Summary.compile(Transfer((-5, 0), 1, 6))
        self.assertIsNone(a.fuse(b))
        fused = b.fuse(a)
        self.assertEqual(fused, b.compose(a))
        assert fused is not None
        self.assertLessEqual(len(fused.moves), len(a.moves))
        self.assertLessEqual(len(fused.writes), len(a.writes) + len(b.writes))
