from __future__ import annotations

import json
import sys
import unittest
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "model"))
from families import pending
from joint import external_outputs
from semantics import blocks, reference
from slices import Independent, Slices
from sparse import Sparse

EVIDENCE = Path(__file__).resolve().parents[1] / "evidence"


def read(name):
    return json.loads((EVIDENCE / (name + ".json")).read_bytes())


class GuardedTransfer(unittest.TestCase):
    def test_paired_interventions(self):
        data = read("watermark")
        self.assertEqual(data["identical_pairs"], 12)
        self.assertEqual(len(data["relations"]), 21)
        for c in data["comparisons"]:
            self.assertEqual(c["original_hash"], c["flipped_hash"])
            self.assertEqual(c["different"], [])
            self.assertEqual(c["modeled_flags"], [])
            self.assertEqual(c["cfg_changed"], c["family"] == "opposite")
            self.assertTrue(c["du_changed"])
            for side in ("old", "new"):
                scores = c[side]
                self.assertEqual(scores["upstream"]["du_fp"], 2)
                self.assertEqual(scores["existing_context_replay"]["du_fp"], 0)
                self.assertEqual(scores["predicate_only"]["du_fp"], 2)
                self.assertEqual(scores["guarded"]["du_fp"], 0)

    def test_exact_inputs(self):
        tally = defaultdict(Counter)
        for case in read("controls").values():
            raw = bytes.fromhex(case["hex"])
            graph = blocks(raw, predicates=True)
            desired = set(map(tuple, case["cfg"]))
            data = set(map(tuple, case["du"]))
            answer, _ = reference(graph)
            self.assertEqual(answer, Slices(graph).solve())
            self.assertEqual(answer, Sparse(graph).solve())
            self.assertFalse(answer.unresolved)
            self.assertFalse(desired - answer.jumps())
            facts = {(pc, i, d - 1) for pc, i, d in answer.uses}
            self.assertFalse(data - facts)
            if case["family"] != "repeated_input":
                self.assertEqual(desired, answer.jumps())
                self.assertEqual(data, facts)
            tally[case["family"]]["extra"] += len(answer.jumps() - desired)
        self.assertEqual(tally["repeated_input"]["extra"], 12)

    def test_controlled_revisit(self):
        for instance in read("factors").values():
            graph = blocks(bytes.fromhex(instance["hex"]), predicates=True)
            oracle, _ = reference(graph)
            sparse = Sparse(graph)
            result = sparse.solve()
            self.assertEqual(result, oracle)
            self.assertEqual(result.jumps(), set(map(tuple, instance["cfg"])))
            self.assertEqual(
                {(p, i, v - 1) for p, i, v in result.uses}, set(map(tuple, instance["du"]))
            )

    def test_sparse_is_not_a_product_of_two_origins(self):
        # Both results depend on the same path through the conditional.
        graph = blocks(bytes.fromhex("5b3460095790600a565b5b9156"), predicates=True)
        solver = Sparse(graph, 0, 3)
        a = solver.solve()
        a.outputs = external_outputs(solver)
        b, _ = reference(graph, 0, 3, outputs=True)
        self.assertEqual(a, b)
        self.assertEqual({p[-1] for p in a.outputs}, {(-1, -2), (-2, -1)})

    def test_one_demand_does_not_cover_all_futures(self):
        for family in ("select", "drain"):
            graph = blocks(pending(6, family), predicates=True)
            solver = Sparse(graph)
            output = solver.solve()
            full, _ = reference(graph)
            self.assertEqual(full, output)
            self.assertEqual(solver.stats()["max_guard"], 1 if family == "select" else 6)

    def test_predicate_alone(self):
        raw = bytes.fromhex(read("watermark")["comparisons"][0]["program"])
        graph = blocks(raw, predicates=True)
        self.assertEqual(len(Independent(graph).solve().jumps() - Sparse(graph).solve().jumps()), 2)

    def test_minimum_required_guards_depend_on_the_observation(self):
        from selection import minimum

        controls = read("controls")
        for expected in read("selection"):
            case = controls[expected["key"]]
            program = blocks(bytes.fromhex(case["hex"]), predicates=True)
            result = minimum(program)
            self.assertEqual(result["minimum"], expected["minimum"])
            if "same_target" in case["family"]:
                self.assertEqual(result["minimum"]["cfg"], [])
                self.assertEqual(len(result["minimum"]["sources"]), 1)
