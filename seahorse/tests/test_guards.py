"""Probe agreement with explicit stacks, including external control values."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "model"))
from joint import external_outputs
from semantics import blocks, reference
from sparse import Sparse


class External(unittest.TestCase):
    def check(self, code, height):
        program = blocks(bytes.fromhex(code), predicates=True)
        expected, _ = reference(program, height=height, outputs=True)
        engine = Sparse(program, height=height)
        answer = engine.solve()
        answer.outputs = external_outputs(engine)
        self.assertEqual(expected, answer)
        return answer.outputs

    def test_external_label_has_a_new_producer(self):
        # A low-bit mask preserves the numeric label. Its producer is the AND.
        self.assertEqual(self.check("61ffff165b56", 1), {(5, -1, 4, 1, ())})
        self.assertEqual(self.check("61ffff1656", 1), {(4, -1, 4, 1, ())})

    def test_taken_external_jump(self):
        self.assertEqual(self.check("57", 2), {(0, -1, -1, 2, ())})
        self.assertFalse(self.check("60009057", 1))

    def test_branch_must_restrict_the_entire_tuple(self):
        # The two paths put different inputs on top. Only the first reaches the exit.
        raw = "34600c57 9090600190601156 5b90600090 5b57"
        # [x,y] becomes [x,1,y] or [y,0,x]; both have touched two inputs.
        self.assertEqual(self.check(raw, 2), {(18, -1, -1, 2, (-2,))})


class Reduction(unittest.TestCase):
    def test_conditional_symbolic_entry(self):
        from reduce import Reduced

        for code, height in [
            ("61ffff165b56", 1),
            ("57", 2),
            ("34600c57 9090600190601156 5b90600090 5b57", 2),
            ("5b3460095790600a565b5b9156", 3),
        ]:
            program = blocks(bytes.fromhex(code), predicates=True)
            expected, _ = reference(program, height=height, outputs=True)
            engine = Reduced(program, height=height)
            actual = engine.solve()
            actual.outputs = external_outputs(engine)
            self.assertEqual(actual, expected)

    def test_known_examples(self):
        import json

        from reduce import Reduced

        files = Path(__file__).resolve().parents[1] / "evidence"
        for f in ("controls", "factors"):
            for row in json.loads((files / (f + ".json")).read_bytes()).values():
                program = blocks(bytes.fromhex(row["hex"]), predicates=True)
                expected, _ = reference(program)
                self.assertEqual(Reduced(program).solve(), expected)
                cutoff = Reduced(program, upper_limit=0)
                self.assertTrue(cutoff.cutoff)
                self.assertEqual(cutoff.solve(), expected)

    def test_infeasible_underflow_does_not_abort_refinement(self):
        from reduce import Reduced

        g = blocks(
            bytes.fromhex(
                "34600d576042602060006017565b6042602260016017565b601e579050565b565b005b5000"
            ),
            predicates=True,
        )
        answer, _ = reference(g)
        self.assertEqual(Reduced(g).solve(), answer)

    def test_repeated_tests_on_unknown_truth(self):
        from reduce import Reduced
        from semantics import start

        e = Reduced(blocks(b"\x00", predicates=True), height=1)
        self.assertEqual(e.normalize(start(0, 1)[0], ((1, 0), (1, 1))), ())


class Selection(unittest.TestCase):
    def test_relaxation_can_admit_an_underflow(self):
        from selection import minimum

        program = blocks(
            bytes.fromhex(
                "34600d576042602060006017565b6042602260016017565b601e579050565b565b005b5000"
            ),
            predicates=True,
        )
        result = minimum(program)
        self.assertTrue(result["sufficient"]["sources"])
        self.assertEqual(result["minimum"], {})
        self.assertIn({"selected": [], "reason": "height"}, result["unresolved"])
