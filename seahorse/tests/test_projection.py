import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from projection import solve, unique


class ProjectionTests(unittest.TestCase):
    def test_copy_cycle_with_initial_value(self):
        sources, bad = solve({"a": {"b"}, "b": {"a", "seed"}}, {"seed": 7}, set())
        self.assertEqual(sources["a"], {7})
        self.assertFalse(bad)

    def test_partial_input_stays_unsupported(self):
        sources, bad = solve({"a": {"b", "input"}, "b": {"b"}}, {"input": 17}, set())
        self.assertEqual(sources["a"], {17})
        self.assertEqual(bad, {"b", "a"})

    def test_multiple_bindings(self):
        self.assertEqual(unique([("s", 0), ("s", 1), ("s", 0)]), {"s": None})


if __name__ == "__main__":
    unittest.main()
