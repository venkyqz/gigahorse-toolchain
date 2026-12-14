"""A forward implementation of signed stack constraints using exact row unions."""

from __future__ import annotations

import ctypes
import json
import sys
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

HERE = Path(__file__).resolve().parent
STATUS = ("closed", "unresolved", "height", "opcode", "states", "work", "capacity", "failed")
MODES = ("literal", "shared", "signed")
PROJECTIONS = ("conditional", "transfers", "slots")
ARITY = (ctypes.c_int * 512)(*map(int, (HERE / "arity.txt").read_text().split()))
Triple = tuple[int, int, int]


@lru_cache(maxsize=1)
def native():
    f = ctypes.CDLL(str(HERE / "build/choice_stack.so")).solve_choices
    i, u = ctypes.c_int, ctypes.c_uint64
    f.argtypes = [
        ctypes.c_char_p,
        i,
        ctypes.POINTER(i),
        i,
        i,
        i,
        i,
        u,
        u,
        ctypes.POINTER(u),
        ctypes.POINTER(i),
        u,
    ]
    f.restype = i
    return f


@dataclass(frozen=True, slots=True)
class Result:
    status: str
    states: int
    work: int
    joins: int
    attempts: int
    rank: int
    excluded: frozenset[Triple]
    transfers: frozenset[Triple]
    uses: frozenset[Triple]
    indexed: frozenset[tuple[int, int, int, int]]


def solve(
    raw: bytes,
    mode="signed",
    *,
    projection="conditional",
    fold=2,
    observe=False,
    bound=120000,
    fuel=32000000,
):
    """Use no unions (0), scan a batch (1), or try a single exact union (2)."""
    if not 0 < len(raw) <= 1_000_000 or bound < 0 or fuel < 0 or fold not in (0, 1, 2):
        raise ValueError("invalid code size or budget")
    stats = (ctypes.c_uint64 * 6)()
    capacity = max(64, len(raw) * (3 if observe else 1))
    while True:
        buf = (ctypes.c_int * (4 * capacity))()
        rc = native()(
            raw,
            len(raw),
            ARITY,
            MODES.index(mode),
            PROJECTIONS.index(projection),
            fold,
            observe,
            bound,
            fuel,
            stats,
            buf,
            capacity,
        )
        if STATUS[rc] != "capacity" or stats[5] > 2_000_000:
            break
        capacity = stats[5]
    observations: list[set[Triple]] = [set(), set(), set()]
    indexed = set()
    if rc == 0:
        for j in range(0, 4 * stats[5], 4):
            kind, pc, dest, origin = buf[j : j + 4]
            if kind >= 3:
                indexed.add((pc, dest, kind - 3, origin))
            else:
                observations[kind].add((pc, dest, origin))
    return Result(
        STATUS[rc],
        stats[0],
        stats[1],
        stats[2],
        stats[3],
        stats[4],
        frozenset(observations[0]),
        frozenset(observations[1]),
        frozenset(observations[2]),
        frozenset(indexed),
    )


def generate(
    folder: Path, raw: bytes, mode="signed", *, fold=2, projection="conditional", protect=False
):
    target = folder / "SHExcluded.facts"
    slots = folder / "SHSlotProof.facts"
    uses = folder / "SHMayUse.facts"
    target.write_bytes(b"")
    slots.write_bytes(b"")
    possible: list[Triple] = []
    if protect:
        uses.write_bytes(b"")
    if mode == "off":
        return {"mode": "off", "status": "off", "exclusions": 0}
    r = solve(raw, mode, fold=fold, projection=projection, observe=protect)
    if r.excluded:
        target.write_text("".join(f"{s:#x}\t{t:#x}\t{v:#x}\n" for s, t, v in sorted(r.excluded)))
    if r.indexed:
        slots.write_text(
            "".join(f"{s:#x}\t{t:#x}\t{i}\t{v:#x}\n" for s, t, i, v in sorted(r.indexed))
        )
    if protect:
        # A lost binding always has the same variable as some excluded
        # transfer. Other definitions need no positive observation table.
        origins = {d for _, _, d in r.excluded} | {d for _, _, _, d in r.indexed}
        possible = sorted((u, i, d) for u, i, d in r.uses if d in origins)
        uses.write_text("".join(f"{u:#x}\t{i}\t{d:#x}\n" for u, i, d in possible))
    return {
        "mode": mode,
        "status": r.status,
        "work": r.work,
        "states": r.states,
        "rank": r.rank,
        "joins": r.joins,
        "attempts": r.attempts,
        "exclusions": len(r.excluded),
        "indexed": len(r.indexed),
        "projection": projection,
        "protected_uses": len(possible),
        "fold": fold,
    }


if __name__ == "__main__":
    folder = Path.cwd()
    code = (folder / "bytecode.hex").read_text().strip().removeprefix("0x").removeprefix("0X")
    option = sys.argv[1] if len(sys.argv) > 1 else "conditional"
    report = generate(
        folder,
        bytes.fromhex(code),
        projection="slots" if option == "protected" else option,
        protect=option == "protected",
    )
    (folder / "seahorse-guard.json").write_text(json.dumps(report) + "\n")
