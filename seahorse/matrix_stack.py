"""Produce sparse destination and slot masks before the native lifting pass."""

from __future__ import annotations

import ctypes
import os
import sys
from functools import lru_cache
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from choice_stack import ARITY, HERE, STATUS

KERNELS = {"plain": 0, "scalar": 1, "avx2": 4, "avx512": 8, "auto": -1}
STAGES = ("matrix_local", "matrix_edges", "matrix")


@lru_cache(maxsize=1)
def library():
    lib = ctypes.CDLL(str(HERE / "build/slot_delivery.so"))
    p = ctypes.c_char_p
    i = ctypes.c_int
    u = ctypes.c_uint64
    lib.deliver_masks.argtypes = [p, i, ctypes.POINTER(i), i, i, i, i, u, u, p, ctypes.POINTER(u)]
    lib.deliver_masks.restype = i
    lib.sea_mask_kernel.argtypes = [i]
    lib.sea_mask_kernel.restype = i
    return lib


def selected(kernel: str) -> int:
    width = library().sea_mask_kernel(KERNELS[kernel])
    if width < 0:
        raise ValueError(f"{kernel} unavailable on this CPU")
    return width


def generate(
    folder: Path, raw: bytes, *, stage="matrix", kernel="auto", bound=120000, fuel=32000000
):
    if stage not in STAGES or not 0 < len(raw) <= 1_000_000 or bound < 0 or fuel < 0:
        raise ValueError("invalid stage, bytecode or resource bound")
    files = [folder / name for name in ("SHExcluded.facts", "SHSlotProof.facts", "SHMayUse.facts")]
    for f in files:
        f.write_bytes(b"")
    if stage == "matrix_local":
        return {"status": "off", "mode": "off", "exclusions": 0, "indexed": 0}
    width = selected(kernel)
    stats = (ctypes.c_uint64 * 11)()
    rc = library().deliver_masks(
        raw,
        len(raw),
        ARITY,
        2,
        2,
        width,
        stage == "matrix",
        bound,
        fuel,
        os.fsencode(folder),
        stats,
    )
    if rc:
        for f in files:
            f.write_bytes(b"")
        if STATUS[rc] == "failed":
            raise RuntimeError("native mask emission failed")
    return {
        "mode": "signed",
        "projection": "slots",
        "status": STATUS[rc],
        "kernel": kernel,
        "lanes": width,
        "states": stats[0],
        "work": stats[1],
        "joins": stats[2],
        "attempts": stats[3],
        "rank": stats[4],
        "exclusions": 0 if rc else stats[5],
        "masks": 0 if rc else stats[6],
        "indexed": 0 if rc else stats[7],
        "candidates": stats[8],
        "inspected": stats[9],
        "protected_uses": stats[10],
    }


if __name__ == "__main__":
    import json

    folder = Path.cwd()
    code = (folder / "bytecode.hex").read_text().strip().removeprefix("0x").removeprefix("0X")
    data = generate(folder, bytes.fromhex(code), stage=sys.argv[1], kernel=sys.argv[2])
    (folder / "seahorse-guard.json").write_text(json.dumps(data) + "\n")
