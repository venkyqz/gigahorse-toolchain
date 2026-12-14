"""Closed microprograms. Tests use input slots in top-first order."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from facts import execute
from overlay import HERE, install


class TestTransport(unittest.TestCase):
    def test_four_stages(self):
        # Re-enter the same jump twice with different pending destinations.
        raw = bytes.fromhex("600356 5b6009601156 5b600f601156 5b56 5b56")
        off, width, target, full = (execute(raw, n) for n in ("off", "width", "target", "all"))
        self.assertEqual(off.frames, b"")
        self.assertIn(b"0x3\t0x10\t1\t0\n", width.frames)
        self.assertEqual(width.frames, target.frames)
        self.assertEqual(width.origins, b"")
        self.assertIn(b"0x3\t0x10\t0\t0\n", target.origins)
        self.assertEqual(full.origins, target.origins)

    def test_same_return_distinct_inputs(self):
        # [x,y,k] -> [x,y] or [y,x]. Independent projections invent [x,x].
        raw = bytes.fromhex("5b3460095790600a565b5b9156")
        r = execute(raw, "all", b"0x0\t0xc\t3\t2\n")
        self.assertEqual(r.origins, b"0x0\t0xc\t0\t2\n")
        self.assertEqual(
            set(r.tuples.splitlines()), {b"0x0\t0xc\t-3\t-1\t-2", b"0x0\t0xc\t-3\t-2\t-1"}
        )

    def test_output_is_either_local_or_formal(self):
        r = execute(bytes.fromhex("5b34600b5750602a600c565b5b9056"), "all", b"0x0\t0xe\t2\t1\n")
        self.assertEqual(r.origins, b"0x0\t0xe\t0\t1\n")
        self.assertEqual(len(r.tuples.splitlines()), 2)

    def test_copy_and_output_numbering(self):
        r = execute(bytes.fromhex("5b9056"), "all", b"0x0\t0x2\t2\t1\n")
        self.assertEqual(r.origins, b"0x0\t0x2\t0\t1\n0x0\t0x2\t1\t0\n")

    def test_refuse_incomplete_witnesses(self):
        for hx, frame in [
            ("5b8156", b"0x0\t0x2\t2\t2\n"),  # live copy remains
            ("5b61ffff1656", b"0x0\t0x5\t1\t0\n"),  # new producer
            ("5b3456", b"0x0\t0x2\t1\t1\n"),  # unknown target
            ("5b9056", b"0x0\t0x2\t2\t0\n"),  # incorrect height
        ]:
            with self.subTest(hx=hx):
                self.assertFalse(execute(bytes.fromhex(hx), "all", frame).origins)

    def test_isolated_logic(self):
        original = (HERE.parent / "logic/functions.dl").read_bytes()
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "copy"
            install(dest)
            self.assertIn(b"!EntryOrigin(next,index,_)", (dest / "logic/functions.dl").read_bytes())
            self.assertEqual(original, (HERE.parent / "logic/functions.dl").read_bytes())
            with self.assertRaises(FileExistsError):
                install(dest)

    def test_monitor_does_not_change_baseline(self):
        with tempfile.TemporaryDirectory() as t:
            temp = Path(t)
            install(temp / "base", baseline=True, measure=True)
            self.assertEqual(
                (HERE.parent / "logic/functions.dl").read_bytes(),
                (temp / "base/logic/functions.dl").read_bytes(),
            )
            with self.assertRaises(ValueError):
                install(temp / "mixed", baseline=True, support=True)
            install(temp / "experiment", support=True)
            self.assertIn(
                "!IncompatibleEntry(next,index,variable)",
                (temp / "experiment/logic/functions.dl").read_text(),
            )


if __name__ == "__main__":
    unittest.main()
