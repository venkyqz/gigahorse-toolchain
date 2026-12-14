"""Check that the linear union test accepts exactly the representable unions."""

from __future__ import annotations

import sys
import unittest
from itertools import combinations, product
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "model"))
from choices import Choice, canonical, covers, join, rank, restrict


def rows(words, n, row=()):
    if len(row) == n:
        yield row
        return
    for w in words:
        yield from rows(words, n, (*row, w))
    anchors = sorted({c.anchor for c in row if isinstance(c, Choice)})
    for a, b in combinations(words, 2):
        yield from rows(words, n, (*row, Choice(len(row), a, b)))
        for i in anchors:
            for x, y in ((a, b), (b, a)):
                yield from rows(words, n, (*row, Choice(i, x, y)))


def expand(row):
    keys = sorted({x.anchor for x in row if isinstance(x, Choice)})
    states = set()
    for variation in product((False, True), repeat=len(keys)):
        assignment = dict(zip(keys, variation, strict=True))
        states.add(
            tuple(
                (x.one if assignment[x.anchor] else x.zero) if isinstance(x, Choice) else x
                for x in row
            )
        )
    return frozenset(states)


class Unions(unittest.TestCase):
    def test_all_representable_sets(self):
        for n, alphabet in ((0, 2), (2, 3), (3, 2), (4, 2)):
            values = tuple((0, i) for i in range(alphabet))
            forms = list(rows(values, n))
            table = {expand(a): a for a in forms}
            self.assertEqual(len(table), len(forms))
            for A, a in table.items():
                self.assertEqual(len(A), 1 << rank(a))
                for B, b in table.items():
                    self.assertEqual(covers(a, b), B <= A)
                    self.assertEqual(join(a, b), table.get(A | B))

    def test_opposite_correlations(self):
        a, b = (0, 1), (0, 2)
        c, d = (0, 3), (0, 4)
        same = Choice(0, a, b), Choice(0, c, d)
        flipped = Choice(0, a, b), Choice(0, d, c)
        self.assertEqual(join(same, flipped), (Choice(0, a, b), Choice(1, c, d)))
        self.assertEqual(restrict(same, 1, lambda x: x == c), (a, c))
        self.assertEqual(canonical(flipped[::-1]), (Choice(0, c, d), Choice(0, b, a)))

    def test_merging_independent_disagreements_would_add_paths(self):
        a, b = (0, 1), (0, 2)
        x = Choice(0, a, b)
        y = Choice(2, a, b)
        self.assertIsNone(join((x, x, y, y), (x, Choice(0, b, a), y, Choice(2, b, a))))


class Lifting(unittest.TestCase):
    def compare(self, raw, height=0):
        from choices import Binary
        from semantics import blocks, reference

        graph = blocks(raw, predicates=True)
        want, _ = reference(graph, height=height, outputs=True)
        engine = Binary(graph, height=height, outputs=True)
        self.assertEqual(engine.solve(), want)
        return engine

    def test_closed_and_incomplete(self):
        import json

        for file in ("controls", "factors"):
            for record in json.loads(
                (Path(__file__).resolve().parents[1] / "evidence" / (file + ".json")).read_bytes()
            ).values():
                self.compare(bytes.fromhex(record["hex"]))
        for code, height in (
            ("61ffff165b56", 1),
            ("57", 2),
            ("34600c57 9090600190601156 5b90600090 5b57", 2),
            ("34600957 6011600c56 5b6014 5b80601756 5b5000 5b5000 5b56", 0),
            ("3456", 0),
        ):
            self.compare(bytes.fromhex(code), height)

    def test_independent_pairs_of_control_words(self):
        from choices import Binary
        from families import correlated
        from semantics import blocks, reference

        for n in (1, 2, 3, 5, 7, 9):
            g = blocks(correlated(n), predicates=True)
            explicit, stats = reference(g)
            m = Binary(g)
            self.assertEqual(m.solve(), explicit)
            self.assertEqual(m.steps, 7 * n + 1)
            self.assertEqual(m.max_rank, n)
            self.assertEqual(stats["states"], 8 * (1 << n) - 7)

    def test_selecting_an_external_exit_restricts_output_aliases(self):
        # Two paths exchange x and y while duplicating the other position.
        self.compare(bytes.fromhex("34600957 9081600d56 5b819090 5b56"), 2)
