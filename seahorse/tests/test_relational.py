"""The packed guard algebra must distinguish a live copy from a new occurrence."""

from __future__ import annotations

import itertools
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "model"))
from families import reused_test
from guarded_stack import generate
from relational import Relational
from semantics import Decline, blocks, reference
from sparse import Sparse


class GuardedTests(unittest.TestCase):
    def test_control_and_ordinary_data_are_joint(self):
        for independent, negated, same, hops in itertools.product(
            (False, True), (False, True), (False, True), (0, 1, 3)
        ):
            code = reused_test(independent=independent, negate=negated, same_target=same, hops=hops)
            p = blocks(code, predicates=True)
            plain = Relational(p, mode="literal").solve()
            shared = Relational(p, mode="shared").solve()
            signed = Relational(p)
            joint = signed.solve()
            self.assertEqual(plain, reference(p)[0])
            self.assertEqual(plain, Sparse(p).solve())
            self.assertLessEqual(joint.jumps(), shared.jumps())
            self.assertLessEqual(shared.uses, plain.uses)
            self.assertEqual(len(plain.jumps() - joint.jumps()), 0 if independent or same else 2)
            self.assertEqual(len(plain.uses - joint.uses), 0 if independent else 4)
            self.assertEqual(len(signed.exclusions()), 0 if independent else 4)
            self.assertEqual(shared, plain if negated else joint)

    def test_loop_rebinds_definition(self):
        # Each round loads a different calldata word at the same PC.
        code = bytes.fromhex("60005b8035600e576020016002565b155000")
        ans = Relational(blocks(code, predicates=True)).solve()
        self.assertIn((15, 0, 11), ans.uses)
        self.assertIn((15, 0, 1), ans.uses)

    def test_signed_bit_crosses_a_block_boundary(self):
        p = blocks(bytes.fromhex("3480155b600857005b600d57005b00"), predicates=True)
        self.assertIn((11, 13), Relational(p, mode="shared").solve().jumps())
        self.assertNotIn((11, 13), Relational(p).solve().jumps())

    def test_control_label_and_masked_producer_remain_separate(self):
        p = blocks(bytes.fromhex("600e61ffff168015600c57005b565b00"), predicates=True)
        a = Relational(p).solve()
        self.assertIn((13, 15, 6, 0, 0), a.transfers)
        # An explicit limitation of signed-only reasoning. The known label
        # is nonzero, but the AND result still gets an independent bit.
        self.assertIn((10, 12), a.jumps())

    def test_literal_ablation_matches_reference(self):
        for label in ("controls", "factors"):
            f = Path(__file__).resolve().parents[1] / "evidence" / (label + ".json")
            for row in json.loads(f.read_bytes()).values():
                p = blocks(bytes.fromhex(row["hex"]), predicates=True)
                self.assertEqual(Relational(p, mode="literal").solve(), reference(p)[0])

    def test_decline_is_permanent(self):
        for raw in ("5000", "0c"):
            engine = Relational(blocks(bytes.fromhex(raw), predicates=True))
            for op in (engine.solve, engine.exclusions, engine.solve):
                with self.assertRaises(Decline):
                    op()

    def test_unsupported_control_never_produces_a_negative_certificate(self):
        with tempfile.TemporaryDirectory() as d:
            target = Path(d)
            report = generate(target, reused_test())
            self.assertEqual(report["exclusions"], 4)
            for raw in ("3456", "5000"):
                summary = generate(target, bytes.fromhex(raw))
                self.assertNotEqual(summary["status"], "closed")
                self.assertFalse((target / "SHExcluded.facts").read_bytes())
            generate(target, reused_test(), limit=1)
            self.assertFalse((target / "SHExcluded.facts").read_bytes())
