from __future__ import annotations

import hashlib
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from facts import execute
from fixtures import factorial

HERE = Path(__file__).resolve().parents[1]


class Fixtures(unittest.TestCase):
    def test_exact_cases(self):
        oracle = json.loads((HERE / "evidence/factors.json").read_text())
        seen = set()
        for name, raw, labels in factorial():
            key = hashlib.sha256(raw).hexdigest()
            case = oracle[key]
            self.assertEqual(name, case["layouts"][0] + "-" + str(case["n"]))
            self.assertEqual(case["locations"], labels)
            self.assertEqual(case["hex"], raw.hex())
            self.assertEqual(
                {p for p, _ in case["cfg"] if p == labels["shared_jump"]}, {labels["shared_jump"]}
            )
            self.assertEqual(
                len([1 for p, _ in case["cfg"] if p == labels["shared_jump"]]), case["n"]
            )
            rows = execute(raw, "all")
            entry = hex(labels["entry"])
            tail = hex(labels["outer_return"])
            self.assertIn(f"{entry}\t{tail}\t2\t1\n".encode(), rows.frames)
            for port, i in [(0, 1), (1, 0)]:
                self.assertIn(f"{entry}\t{tail}\t{port}\t{i}\n".encode(), rows.origins)
            seen.add(key)
        self.assertEqual(len(seen), 36)
        self.assertEqual(seen, set(oracle))

    def test_controlled_baselines(self):
        files = HERE / "evidence"
        outcomes = json.loads((files / "outcomes.json").read_text())
        self.assertEqual(len(outcomes), 36)
        for name, row in outcomes.items():
            self.assertTrue(all(row[n]["cfg_exact"] for n in ("base", "width", "all")))
            self.assertEqual(
                row["base"]["entry"] != row["all"]["entry"], name.startswith("preload-guard-")
            )
        for arm, expected in [
            ("base", (1044, 66, 244)),
            ("width", (1068, 90, 220)),
            ("all", (1068, 24, 220)),
        ]:
            actual = tuple(sum(r[arm][k] for r in outcomes.values()) for k in ("tp", "fp", "fn"))
            self.assertEqual(actual, expected)

    def test_internal_support_is_a_separate_projection(self):
        key = "preload-guard-0-4"
        raw = next(code for name, code, _ in factorial() if name == key)
        old = execute(raw, "all")
        new = execute(raw, "support")
        self.assertEqual(
            (new.frames, new.origins, new.tuples), (old.frames, old.origins, old.tuples)
        )
        self.assertFalse(old.uses)
        self.assertEqual(set(new.uses.splitlines()), {b"0x20\t0x60\t0\t-1", b"0x20\t0x62\t0\t-1"})

    def test_native_replay(self):
        cases = json.loads((HERE / "evidence/revisit.json").read_text())["examples"]
        self.assertEqual(len(cases), 15)
        for case in cases:
            first = case["bounds"][0]
            four = case["bounds"][3]
            self.assertEqual(first["reduced"], case["native"]["base"]["effect"])
            self.assertEqual(first["reduced"], [1, 13])
            self.assertEqual(four["reduced"], [1, 8])
            pairs = {tuple(p[1:]) for p in four["pairs"]}
            self.assertIn((2, 8), pairs)
            self.assertNotIn((1, 8), pairs)


if __name__ == "__main__":
    unittest.main()
