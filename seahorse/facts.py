"""Read runtime bytecode and create only the SeaHorse inputs, never a TAC patch."""

from __future__ import annotations

import argparse
import ctypes
import tempfile
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent


@dataclass(frozen=True)
class Transfer:
    frames: bytes
    origins: bytes
    tuples: bytes
    counts: tuple[int, ...]
    uses: bytes


def execute(raw, stage, frames=None):
    """Passing a frame table is for tests of the second pass only."""
    if not raw or len(raw) > 1_000_000:
        raise ValueError("invalid code size")
    with tempfile.TemporaryDirectory() as folder:
        work = Path(folder)
        table = work / "FrameExit.facts"
        ports = work / "ExitOrigin.facts"
        records = work / "tuples.tsv"
        support = work / "RelativeUse.facts"
        ptr = ctypes.c_char_p
        out = ctypes.POINTER(ctypes.c_int)
        lib = HERE / "build"
        common = raw, len(raw), bytes(HERE / "arity.txt"), bytes(table)
        if frames is None:
            selector = ctypes.CDLL(str(lib / "reentry.so")).reentry
            selector.argtypes = [ptr, ctypes.c_size_t, ptr, ptr, out]
            selector.restype = ctypes.c_int
            if selector(*common, (ctypes.c_int * 4)()):
                raise RuntimeError("frame pass failed")
        else:
            table.write_bytes(frames)
        derive = ctypes.CDLL(str(lib / "origin.so")).derive_ports
        derive.argtypes = [ptr, ctypes.c_size_t, ptr, ptr, ptr, ptr, ptr, out]
        derive.restype = ctypes.c_int
        counts = (ctypes.c_int * 5)()
        if derive(
            *common,
            bytes(ports),
            bytes(records),
            bytes(support) if stage == "support" else None,
            counts,
        ):
            raise RuntimeError("exit pass failed")
        rows = ports.read_bytes()
        if stage == "target":
            rows = b"".join(
                line for line in rows.splitlines(keepends=True) if line.split()[2] == b"0"
            )
        if stage in ("off", "width"):
            rows = b""
        return Transfer(
            b"" if stage == "off" else table.read_bytes(),
            rows,
            records.read_bytes(),
            tuple(counts),
            support.read_bytes() if stage == "support" else b"",
        )


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("facts", type=Path, help="Gigahorse input folder containing bytecode.hex")
    cli.add_argument("--stage", choices=("off", "width", "target", "all", "support"), default="all")
    args = cli.parse_args()
    folder = args.facts
    source = (folder / "bytecode.hex").read_text().strip()
    raw = bytes.fromhex(source.removeprefix("0x").removeprefix("0X"))
    t = execute(raw, args.stage)
    for name, body in [
        ("FrameExit.facts", t.frames),
        ("ExitOrigin.facts", t.origins),
        ("ReturnTuples.tsv", t.tuples),
        ("RelativeUse.facts", t.uses),
    ]:
        (folder / name).write_bytes(body)
    print("Entries, completed, return vectors, unanimous ports, visits", *t.counts)


if __name__ == "__main__":
    main()
