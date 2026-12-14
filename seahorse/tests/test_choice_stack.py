"""Compare exact signed rows to independently requested guards and observations."""

from __future__ import annotations

import itertools
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "model"))
from choice_stack import generate, solve
from delivery import reconstruct
from families import consumed_choices, correlated, paired, pending, permuted_payloads, reused_test
from relational import Relational
from semantics import blocks
from stack import HERE, HOST, transport


class SignedRowTests(unittest.TestCase):
    def compare(self, raw):
        program = blocks(raw, predicates=True)
        for mode in ("literal", "shared", "signed"):
            a = Relational(program, mode=mode)
            v = a.solve()
            self.assertFalse(v.unresolved)
            transfers = {(p, t - 1, d - 1) for p, t, d, _, _ in v.transfers}
            uses = {(p, i, d - 1) for p, i, d in v.uses}
            edges = {(e.source[0], e.dest[0]) for e in a.physical_edges()}
            observed = solve(raw, mode, projection="slots")
            recovered, _ = reconstruct(program, edges, observed.excluded, observed.indexed)
            self.assertEqual(recovered, uses)
            expected = a.exclusions()
            for fold in (0, 1, 2):
                with self.subTest(raw=raw.hex(), mode=mode, fold=fold):
                    r = solve(raw, mode, fold=fold, observe=True)
                    self.assertEqual(r.status, "closed")
                    self.assertEqual(r.transfers, transfers)
                    self.assertEqual(r.uses, uses)
                    self.assertEqual(r.excluded, expected)
                    if fold == 2:
                        self.assertLessEqual(r.attempts, 3 * r.states)

    def test_lifting_fixtures(self):
        for name in ("controls", "factors"):
            for row in json.loads((HERE / "evidence" / (name + ".json")).read_bytes()).values():
                self.compare(bytes.fromhex(row["hex"]))
        for a, b, c, n in itertools.product((False, True), (False, True), (False, True), (0, 1, 3)):
            self.compare(reused_test(independent=a, negate=b, same_target=c, hops=n))

    def test_occurrences_masks_and_back_edges(self):
        for sequence in (
            "60005b8035600e576020016002565b155000",
            "600160005b80600d57906004565b90600456",
            "3480155b600857005b600d57005b00",
            "600e61ffff168015600c57005b565b00",
            "5b5f56",
            "60015b8060095750005b1500",
        ):
            self.compare(bytes.fromhex(sequence))

    def test_pairwise_marginals_do_not_determine_delivery(self):
        results = []
        for flip in (False, True):
            raw = permuted_payloads(flip)
            self.compare(raw)
            result = solve(raw, observe=True)
            self.assertFalse(result.excluded)
            # Each successor reads the three surviving words from the top.
            relation = {
                (t, i, d)
                for t in (24, 32)
                for i in range(3)
                for u, operand, d in result.uses
                if u == t + 1 + 2 * i and operand == 0
            }
            self.assertEqual(len(relation), 6)
            all_slots = {(i, d) for _, i, d in relation}
            expected = {
                (23, t, i, d) for t in (24, 32) for i, d in all_slots if (t, i, d) not in relation
            }
            a = Relational(blocks(raw, predicates=True))
            a.solve()
            graph = {(e.source[0], e.dest[0]) for e in a.physical_edges()}
            weak, _ = reconstruct(a.program, graph, set(), set())
            self.assertEqual(len(weak - result.uses), 6)
            for fold in (0, 1, 2):
                indexed = solve(raw, projection="slots", fold=fold, observe=True)
                self.assertEqual(indexed.uses, result.uses)
                self.assertEqual(indexed.transfers, result.transfers)
                self.assertEqual(indexed.indexed, expected)
                self.assertFalse(indexed.excluded)
                self.assertFalse(solve(raw, projection="transfers", fold=fold).excluded)
            results.append((result.transfers, relation))
        (jumps, a), (other, b) = results
        self.assertEqual(jumps, other)
        self.assertTrue(a.isdisjoint(b))
        for i, j in itertools.combinations(range(3), 2):
            self.assertEqual({(r[i], r[j]) for r in a}, {(r[i], r[j]) for r in b})

    def test_edge_wide_exclusions_subsume_slot_exclusions(self):
        raw = correlated(4)
        coarse = solve(raw, projection="transfers")
        full = solve(raw, projection="slots")
        self.assertTrue(full.excluded)
        self.assertEqual(coarse.excluded, full.excluded)
        self.assertFalse(any((s, t, d) in full.excluded for s, t, i, d in full.indexed))
        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder)
            generate(p, permuted_payloads(), projection="slots")
            self.assertEqual(len((p / "SHSlotProof.facts").read_text().splitlines()), 6)
            generate(p, bytes.fromhex("3456"), projection="slots")
            self.assertFalse((p / "SHSlotProof.facts").read_bytes())
            self.assertFalse((p / "SHExcluded.facts").read_bytes())

    def test_implicit_fall_off_end_still_partitions_producers(self):
        # Offset 46 is a conditional jump at the physical end of the program.
        raw = bytes.fromhex(
            "600734601c57366014575060086001602b6023565b600160256023565b6003905f602b5b565b005b1550005b602757"
        )
        for candidate in (raw, raw + b"\x00"):
            self.compare(candidate)
            r = solve(candidate, projection="slots", observe=True)
            self.assertIn((46, 39, 0), r.excluded)
            self.assertIn((40, 0, 11), r.uses)
            self.assertNotIn((40, 0, 0), r.uses)
            self.assertTrue(all(t >= 0 for _, t, _ in r.excluded))

    def test_complementary_families(self):
        for n in (1, 2, 4, 8, 10):
            for raw, count in (
                (correlated(n), 7 * n + 1),
                (paired(n), 3 * n + 1),
                (consumed_choices(n), 3 * n + 1),
                (pending(n, "drain"), 5 * n + 1),
            ):
                baseline = solve(raw, observe=True, fold=0)
                compact = solve(raw, observe=True, fold=2)
                self.assertEqual((compact.status, baseline.status), ("closed", "closed"))
                self.assertEqual(
                    (compact.transfers, compact.uses, compact.excluded),
                    (baseline.transfers, baseline.uses, baseline.excluded),
                )
                self.assertEqual(compact.states, count)
                self.assertLessEqual(compact.attempts, 3 * compact.states)
            self.assertEqual(solve(correlated(n), fold=0).states, 8 * 2**n - 7)
        self.assertEqual(solve(correlated(64)).states, 449)

    def test_incomplete_proofs_cannot_remove_anything(self):
        for raw, status in (("3456", "unresolved"), ("5000", "height"), ("0c", "opcode")):
            r = solve(bytes.fromhex(raw), observe=True)
            self.assertEqual(r.status, status)
            self.assertFalse(r.excluded or r.transfers or r.uses)
        self.assertEqual(solve(reused_test(), bound=0).status, "states")
        self.assertEqual(solve(reused_test(), fuel=0).status, "work")
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)
            self.assertEqual(generate(p, reused_test())["exclusions"], 4)
            self.assertEqual(generate(p, bytes.fromhex("3456"))["status"], "unresolved")
            self.assertEqual((p / "SHExcluded.facts").read_bytes(), b"")

    def test_support_is_checked_at_the_actual_ir_slot(self):
        src = (HOST / "logic/functions.dl").read_text()
        strict = transport(src, supported=False)
        safe = transport(src, supported=True)
        self.assertIn("!SHExcludedInIR(from,next,variable)", strict)
        self.assertNotIn("SHStrongIn(", strict)
        self.assertEqual(safe.count(".decl SHStrongIn("), 1)
        self.assertEqual(safe.count("!SHStrongIn(next,index,_)"), 1)
        self.assertEqual(safe.count("!SHExcludedInIR(from,next,variable)"), 2)
        self.assertIn("SHStrongIn(entry, n, var)", safe)
        with_slots = transport(src, supported=True, indexed=True)
        self.assertEqual(with_slots.count("!SHWrongSlotIR(from,next,index,variable)"), 2)
        self.assertEqual(with_slots.count("!SHStrongIn(next,index,_)"), 1)
        with self.assertRaises(ValueError):
            transport(safe, supported=True)
