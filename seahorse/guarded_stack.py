"""Optional guarded transport for the main global analysis. No evaluator input."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Literal

sys.path.insert(0, str(Path(__file__).resolve().parent / "model"))
from relational import Mode, Relational
from semantics import Decline, blocks


def generate(
    folder: Path, raw: bytes, mode: Mode | Literal["off"] = "signed", limit: int = 1_000_000
):
    target = folder / "SHExcluded.facts"
    target.write_bytes(b"")
    records = set()
    steps = 0
    status = "off"
    if mode != "off":
        try:
            engine = Relational(blocks(raw, predicates=True), mode=mode, limit=limit)
            records = engine.exclusions()
            steps = engine.steps
            status = "closed"
        except (Decline, MemoryError) as error:
            status = str(error) or type(error).__name__
    if records:
        target.write_text("".join(f"{s:#x}\t{t:#x}\t{v:#x}\n" for s, t, v in sorted(records)))
    return {"mode": mode, "status": status, "work": steps, "exclusions": len(records)}


if __name__ == "__main__":
    folder = Path.cwd()
    code = (folder / "bytecode.hex").read_text().strip().removeprefix("0x").removeprefix("0X")
    result = generate(folder, bytes.fromhex(code))
    (folder / "seahorse-guard.json").write_text(json.dumps(result) + "\n")
