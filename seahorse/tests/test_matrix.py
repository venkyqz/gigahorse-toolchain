"""Compare slot masks, including overflow words, with the tuple representation."""

from __future__ import annotations

import ctypes
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "model"))
import choice_stack
import matrix_stack
from families import correlated, permuted_payloads, reused_test
from stack import HERE, HOST, prepare


def deep(n):
    # Put three payloads beneath a branch. Preserve the destination on
    # top while pushing n padding words. The payload roles cross a word
    # boundary, although every instruction accesses only the near prefix.
    raw = bytearray.fromhex("600160026003600035")
    targets = {}
    refs = []

    def push(label):
        refs.append((len(raw) + 1, label))
        raw.extend((97, 0, 0))

    def mark(label):
        targets[label] = len(raw)
        raw.append(91)

    push("second")
    raw.extend((87, 144))
    push("A")
    push("join")
    raw.append(86)
    mark("second")
    raw.append(145)
    push("B")
    mark("join")
    raw.extend((95, 144) * n)
    raw.append(86)
    for dst in ("A", "B"):
        mark(dst)
        raw.extend((80,) * n)
        raw.extend((21, 80) * 3)
        raw.append(0)
    for i, label in refs:
        raw[i : i + 2] = targets[label].to_bytes(2, "big")
    return bytes(raw)


def columns(root, filename):
    return {
        tuple(int(x, 0) for x in row.split()) for row in (root / filename).read_text().splitlines()
    }


class Masks(unittest.TestCase):
    def test_masks_and_protected_reads(self):
        cases = [deep(n) for n in (0, 1, 15, 16, 17, 61, 62, 63, 64, 65, 127, 128, 511, 1020)]
        cases.extend(
            [
                correlated(6),
                permuted_payloads(),
                reused_test(negate=True, hops=1),
                bytes.fromhex("600160005b80600d57906004565b90600456"),
                bytes.fromhex(
                    "600734601c57366014575060086001602b6023565b600160256023565b6003905f602b5b565b005b1550005b602757"
                ),
            ]
        )
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d)
            for raw in cases:
                # Both shared objects must receive the opcode metadata even
                # when the same process initialized the other solver first.
                expected = choice_stack.solve(raw, observe=True, projection="slots")
                self.assertEqual(expected.status, "closed")
                before = None
                for mode in matrix_stack.KERNELS:
                    if matrix_stack.library().sea_mask_kernel(matrix_stack.KERNELS[mode]) < 0:
                        continue
                    info = matrix_stack.generate(folder, raw, kernel=mode)
                    self.assertEqual(info["status"], "closed")
                    self.assertEqual(info["states"], expected.states)
                    self.assertEqual(info["work"], expected.work)
                    self.assertLessEqual(info["inspected"], info["candidates"])
                    facts = {f.name: f.read_bytes() for f in folder.glob("*.facts")}
                    if before is not None:
                        self.assertEqual(facts, before)
                    before = facts
                edges = columns(folder, "SHExcluded.facts")
                self.assertEqual(edges, expected.excluded)
                slots = set()
                for src, t, v, chunk, mask in columns(folder, "SHSlotProof.facts"):
                    self.assertTrue(0 <= chunk < 16 and 0 < mask < 2**64)
                    slots.update((src, t, 64 * chunk + i, v) for i in range(64) if mask & (1 << i))
                self.assertEqual(slots, expected.indexed)
                producers = {x[-1] for x in edges | slots}
                self.assertEqual(
                    columns(folder, "SHMayUse.facts"),
                    {x for x in expected.uses if x[2] in producers},
                )

    def test_stage_switches_retract_stale_facts(self):
        with tempfile.TemporaryDirectory() as d:
            target = Path(d)
            matrix_stack.generate(target, permuted_payloads())
            self.assertTrue(columns(target, "SHSlotProof.facts"))
            matrix_stack.generate(target, permuted_payloads(), stage="matrix_edges")
            self.assertFalse(columns(target, "SHMayUse.facts"))
            self.assertTrue(columns(target, "SHSlotProof.facts"))
            for stage, bound, fuel in (
                ("matrix_local", 10, 100),
                ("matrix", 0, 100),
                ("matrix", 10, 1),
            ):
                r = matrix_stack.generate(
                    target, permuted_payloads(), stage=stage, bound=bound, fuel=fuel
                )
                self.assertNotEqual(r["status"], "closed")
                self.assertFalse(any(f.read_bytes() for f in target.glob("*.facts")))

    def test_interior_opcode_reads(self):
        lib = ctypes.CDLL(str(HERE / "build/stack_fused.so"))
        for name, n in (("sea_demand", 2), ("sea_count", 1), ("sea_lane", 2)):
            f = getattr(lib, name)
            f.argtypes = [ctypes.c_int64] * n
            f.restype = ctypes.c_int64
        for n in range(1, 17):
            for pop, op, indices in ((n, n, [n - 1]), (n + 1, -n, [0, n]), (n, 0, list(range(n)))):
                mask = lib.sea_demand(pop, op)
                self.assertEqual(mask, sum(1 << i for i in indices))
                self.assertEqual(
                    [lib.sea_lane(mask, j) for j in range(lib.sea_count(mask))], indices
                )
        self.assertEqual(lib.sea_lane(0, 1023), 1023)

    def test_before_ssa(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)
            addon = p / "addon"
            addon.mkdir()
            for f in ("libfunctors.so", "functor_includes.dl"):
                (addon / f).touch()
            original = (HOST / "logic/functions.dl").read_bytes()
            prepare(p / "engine", addon, "matrix")
            logic = p / "engine/logic"
            self.assertIn(
                "SHSlotMask(caller,callee,variable,index/64",
                (logic / "global_components.dl").read_text(),
            )
            self.assertIn("SHRequireIn", (logic / "functions.dl").read_text())
            self.assertIn("@sea_lane", (logic / "local_components.dl").read_text())
            self.assertEqual((HOST / "logic/functions.dl").read_bytes(), original)
