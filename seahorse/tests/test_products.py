"""Differential checks against explicit local and global semantics."""

from __future__ import annotations

import itertools
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "model"))
from families import paired, pending
from products import Observations, Products
from semantics import blocks, reference

ROOT = Path(__file__).resolve().parents[1]


class Join(unittest.TestCase):
    def setUp(self):
        self.obs = Observations(blocks(bytes.fromhex("600060016002")))
        self.a, self.b, self.c = (0, 1), (0, 3), (0, 5)

    def project(self, row):
        return {
            (tuple(map(self.obs.key, stack)), i, w)
            for stack in itertools.product(*row)
            for i, w in enumerate(stack)
        }

    def test_exact_criterion(self):
        columns = [
            frozenset(s)
            for n in (1, 2, 3)
            for s in itertools.combinations((self.a, self.b, self.c), n)
        ]
        rows = list(itertools.product(columns, repeat=2))
        summaries = {r: self.project(r) for r in rows}
        for left, right in itertools.product(rows, repeat=2):
            hull = tuple(x | y for x, y in zip(left, right, strict=True))
            ok = summaries[hull] == summaries[left] | summaries[right]
            self.assertEqual(self.obs.merge(left, right), hull if ok else None)
        self.assertEqual(self.obs.merge((), ()), ())

    def test_equal_control_allows_two_data_differences(self):
        s, t = frozenset((self.b,)), frozenset((self.c,))
        self.assertEqual(self.obs.merge((s, t), (t, s)), (s | t, s | t))
        # Distinguishing zero vs nonzero in the first column protects the second.
        self.assertIsNone(self.obs.merge((frozenset((self.a,)), t), (t, s)))

    def test_negative_input_tags_remain_distinct(self):
        x, y = frozenset(((-1, -1),)), frozenset(((-2, -2),))
        self.assertIsNone(self.obs.merge((x, y), (y, x)))


class Agreement(unittest.TestCase):
    def compare(self, code, height=0):
        program = blocks(code, predicates=True)
        engine = Products(program, height=height)
        expect, _ = reference(program, height=height)
        self.assertEqual(engine.solve(), expect)
        return engine

    def test_empirical_controls(self):
        for kind in ("controls", "factors"):
            for row in json.loads((ROOT / "evidence" / (kind + ".json")).read_bytes()).values():
                self.compare(bytes.fromhex(row["hex"]))

    def test_exponential_families(self):
        for n in (1, 3, 5, 8):
            self.compare(pending(n, "select"))
            self.compare(pending(n, "drain"))
            engine = self.compare(paired(n))
            self.assertEqual(engine.steps, 3 * n + 1)
            self.assertEqual(engine.largest, 4**n)

    def test_producer_and_label_are_separate(self):
        self.compare(bytes.fromhex("61ffff165b56"), 1)
        self.compare(bytes.fromhex("57"), 2)
        self.compare(bytes.fromhex("34600c57 9090600190601156 5b90600090 5b57"), 2)

    def test_split_duplicated_guard(self):
        # Different labels cross a join, get duplicated and are read twice.
        engine = self.compare(
            bytes.fromhex("34600957 6011600c56 5b6014 5b80601756 5b5000 5b5000 5b56")
        )
        self.assertGreater(engine.splits, 0)
