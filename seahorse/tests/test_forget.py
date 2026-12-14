"""Check the guard elimination rule against uncontracted observation propagation."""

from __future__ import annotations

import itertools
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "model"))
from families import consumed_choices, correlated, paired, pending, reused_test
from forget import Forget
from relational import Relational
from semantics import blocks, reference


class Eliminate(unittest.TestCase):
    def test_folded_back_edge_can_demand_a_new_slot(self):
        # Both arms swap the two inputs and return to the same head.
        raw = bytes.fromhex("600160005b80600d57906004565b90600456")
        p = blocks(raw, predicates=True)
        a, b = Relational(p), Forget(p)
        self.assertEqual(a.solve().jumps(), {(8, 13), (12, 4), (17, 4)})
        self.assertEqual(a.solve(), b.solve())
        self.assertEqual(a.exclusions(), b.exclusions())
        self.assertEqual(set(a.physical_edges()), set(b.physical_edges()))

    def test_common_suffix(self):
        for n in (1, 2, 3, 4, 6, 8, 10):
            p = blocks(consumed_choices(n), predicates=True)
            baseline = Relational(p)
            compact = Forget(p)
            answer, volume = reference(p)
            self.assertEqual(answer, baseline.solve())
            self.assertEqual(answer, compact.solve())
            self.assertEqual(volume["states"], 3 * n + 1)
            self.assertEqual(baseline.stats()["guards"], 6 * (1 << n) - 3 * n - 5)
            self.assertEqual(compact.stats()["guards"], n * n + 1)

    def test_side_entries_and_partial_observations(self):
        codes = [
            bytes.fromhex(row["hex"])
            for name in ("controls", "factors")
            for row in json.loads(
                (Path(__file__).resolve().parents[1] / "evidence" / (name + ".json")).read_bytes()
            ).values()
        ]
        codes.extend(
            reused_test(independent=a, negate=b, same_target=c, hops=n)
            for a, b, c, n in itertools.product(
                (False, True), (False, True), (False, True), (0, 1, 3)
            )
        )
        for n in (1, 2, 3, 4):
            codes.extend(
                [
                    correlated(n),
                    paired(n),
                    pending(n, "drain"),
                    pending(n, "select"),
                    consumed_choices(n),
                ]
            )
        for mode in ("literal", "shared", "signed"):
            counts = set()
            for raw in codes:
                p = blocks(raw, predicates=True)
                a = Relational(p, mode=mode)
                b = Forget(p, mode=mode)
                self.assertEqual(a.solve(), b.solve())
                self.assertEqual(a.exclusions(), b.exclusions())
                self.assertEqual(set(a.physical_edges()), set(b.physical_edges()))
                counts.update(b.counts)
            self.assertEqual(counts, {"common_guard", "common_word", "split_guard", "split_word"})

    def test_distinct_data_require_the_original_choice(self):
        # Same arrival point and control, different direct definitions.
        p = blocks(paired(3), predicates=True)
        folded = Forget(p)
        self.assertEqual(folded.solve(), Relational(p).solve())
        self.assertGreater(folded.counts["common_guard"], 0)
        self.assertGreater(folded.counts["split_word"], 0)
