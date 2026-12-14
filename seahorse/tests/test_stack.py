"""Differential checks of the native local abstraction and non-invasive installation."""

from __future__ import annotations

import ctypes
import random
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from stack import HERE, HOST, global_transfer, local, prepare


class Local(unittest.TestCase):
    implementation = "stack_summary.so"

    @classmethod
    def setUpClass(cls):
        cls.bin = ctypes.CDLL(str(HERE / "build" / cls.implementation))
        for name, n in (("sea_step", 5), ("sea_read", 2), ("sea_prefix", 1)):
            fn = getattr(cls.bin, name)
            fn.argtypes = [ctypes.c_int64] * n
            fn.restype = ctypes.c_int64

    def test_raw_and_tac_stack_effects(self):
        rng = random.Random(887)
        for _ in range(18):
            root = 0
            row = list(range(500))
            snapshots = []
            for _ in range(80):
                op = rng.choice(("push", "pop", "other", "dup", "swap", "copy", "exchange"))
                pos = rng.randint(1, 16)
                kind = pos if op in ("dup", "copy") else -pos if op in ("swap", "exchange") else 0
                pop = (
                    pos
                    if kind > 0
                    else pos + 1
                    if kind < 0
                    else 0
                    if op == "push"
                    else rng.randint(1, 4)
                )
                value = (
                    -rng.randint(1, 10_000) if op in ("push", "other", "copy", "exchange") else 0
                )
                extra = value - 10001 if op == "exchange" else 0
                if kind > 0:
                    row.insert(0, value or row[pos - 1])
                elif kind < 0:
                    row[0], row[pos] = (value, extra) if value else (row[pos], row[0])
                else:
                    del row[:pop]
                    if value:
                        row.insert(0, value)
                root = self.bin.sea_step(root, pop, kind, value, extra)
                delta = len(row) - 500
                expected = len(row)
                while expected > max(0, delta) and row[expected - 1] == expected - 1 - delta:
                    expected -= 1
                self.assertEqual(self.bin.sea_prefix(root), expected)
                self.assertEqual([self.bin.sea_read(root, i) for i in range(21)], row[:21])
                snapshots.append((root, row[0]))
            for ref, top in snapshots:
                self.assertEqual(self.bin.sea_read(ref, 0), top)

    def test_swap_cancellation_and_missing_second_definition(self):
        for n in range(1, 17):
            k = self.bin.sea_step(0, n + 1, -n, 0, 0)
            self.assertEqual(self.bin.sea_read(k, n), 0)
            self.assertEqual(self.bin.sea_step(k, n + 1, -n, 0, 0), 0)
        hole = self.bin.sea_step(0, 3, -2, -42, 0)
        self.assertEqual(self.bin.sea_read(hole, 2), 2**63 - 1)
        self.assertEqual(self.bin.sea_read(hole, 3), 3)


class Installation(unittest.TestCase):
    def test_replacement_only_affects_front_of_copy(self):
        with tempfile.TemporaryDirectory() as path:
            root = Path(path)
            addon = root / "addon"
            addon.mkdir()
            for name in ("functor_includes.dl", "libfunctors.so"):
                (addon / name).touch()
            local_path = HOST / "logic/local_components.dl"
            source = local_path.read_text()
            for mode in ("off", "local", "on", "bits", "fused"):
                dest = root / mode
                prepare(dest, addon, mode)
                self.assertEqual(
                    (dest / "logic/functions.dl").read_bytes(),
                    (HOST / "logic/functions.dl").read_bytes(),
                )
                self.assertEqual(
                    "sea_step" in (dest / "logic/local_components.dl").read_text(), mode != "off"
                )
                self.assertEqual(
                    "SeaAnalysis" in (dest / "logic/global.dl").read_text(),
                    mode in ("on", "bits", "fused"),
                )
                self.assertEqual(local_path.read_text(), source)
            with self.assertRaises(FileExistsError):
                prepare(root / "on", addon, "on")

    def test_layout_drift_fails_closed(self):
        with self.assertRaises(ValueError):
            local("")
        with self.assertRaises(ValueError):
            global_transfer("")


class Judgments(unittest.TestCase):
    def test_negative_facts_require_an_upper_bound(self):
        from ablate_stack import audit, digest

        def row(xs):
            return {
                "outcome": "ok",
                "jumps": xs,
                "du": [],
                "answers": {"jumps": digest(xs), "du": digest([])},
            }

        a, b, c = (13, 21), (13, 42), (13, 55)
        before = row([a, b])
        after = row([a, c])
        self.assertEqual(audit(before, after)["verdict"], "unresolved")
        positive = {"jumps": {"observed": [a, c]}}
        self.assertEqual(audit(before, after, positive)["verdict"], "unresolved")
        oracle = {"jumps": {"observed": [a, c], "possible": [a, c]}}
        self.assertEqual(audit(before, after, oracle)["verdict"], "precision_gain")
        self.assertEqual(audit(after, before, oracle)["verdict"], "regression")
        self.assertEqual(audit(before, before, oracle)["verdict"], "equal")
        self.assertEqual(audit(before, {"outcome": "capped"})["verdict"], "coverage")


class Packed(Local):
    implementation = "stack_bits.so"

    def test_cross_the_lane_and_index_bounds(self):
        root = 0
        before = list(range(1000))
        previous = []
        for i in range(168):
            previous.append((root, before[:50]))
            if i % 7 == 0:
                root = self.bin.sea_step(root, 17, -16, 0, 0)
                before[0], before[16] = before[16], before[0]
            elif i % 5 == 0:
                root = self.bin.sea_step(root, 1, 0, 0, 0)
                del before[0]
            elif i % 3 == 0:
                root = self.bin.sea_step(root, 16, 16, 0, 0)
                before.insert(0, before[15])
            else:
                root = self.bin.sea_step(root, 0, 0, -i - 1, 0)
                before.insert(0, -i - 1)
            self.assertEqual([self.bin.sea_read(root, j) for j in range(80)], before[:80])
        for state, expected in previous:
            self.assertEqual([self.bin.sea_read(state, j) for j in range(50)], expected)


class Frame(unittest.TestCase):
    def test_joint_effects(self):
        lib = ctypes.CDLL(str(HERE / "build/stack_fused.so"))
        for f, n in (("sea_effect", 3), ("sea_need", 1), ("sea_height", 1)):
            fn = getattr(lib, f)
            fn.argtypes = [ctypes.c_int64] * n
            fn.restype = ctypes.c_int64
        rng = random.Random(504)
        w = m = d = 0
        for _ in range(5000):
            pop = rng.randrange(18)
            delta = rng.randrange(18) - pop
            m = max(m, pop - d)
            d += delta
            w = lib.sea_effect(w, pop, delta)
            self.assertEqual((lib.sea_need(w), lib.sea_height(w)), (m, m + d))
        self.assertEqual(lib.sea_effect(-1, 3, -2), -1)

    def test_one_local_recursion_replaces_two_height_scans(self):
        new = local((HOST / "logic/local_components.dl").read_text(), fused=True)
        self.assertNotIn("StatementPopDelta(", new)
        self.assertNotIn("StatementStackDelta(", new)
        self.assertIn("@sea_effect(w,pop,delta)", new)
