"""Run one upstream solver on a runtime byte string. No evaluation labels."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import resource
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from facts import execute
from projection import Projection, rows

from src import blockparse, exporter


def sha(blob):
    return hashlib.sha256(blob).hexdigest()


def generate(folder, raw, depth):
    code = "0x" + raw.hex()
    generator = exporter.EVMBlockExporter(
        str(folder), blockparse.EVMBytecodeParser(code).parse(), True, code, {}, True
    )
    generator.export()
    (folder / "MaxContextDepth.csv").write_text(f"{depth}\n")


def observe(out, raw):
    info = {k: int(n) for k, n in rows(out, "BenchSize")}
    for label in (
        "Contexts",
        "ReachableUnderContext",
        "DataFlowImprecision",
        "MissingJumpTargetAnyCtx",
        "UnknownOperand",
        "StmtMissingOperand",
        "PolymorphicTargetSameCtx",
    ):
        info[label] = sum(1 for _ in rows(out, "Analytics_" + label))
    info["phi"] = sum(1 for _ in rows(out, "PHILocation"))
    sig = {k: [int(n)] for k, n in rows(out, "NumberOfFunctionArguments")}
    for k, n in rows(out, "NumberOfFunctionReturnArguments"):
        sig[k].append(int(n))
    x = Projection(raw, out)
    du, unknown = x.query()
    selected = []
    if (out / "AppliedOrigin.csv").is_file():
        selected = sorted((out / "AppliedOrigin.csv").read_text().splitlines())
    return {
        "n": info,
        "sig": sig,
        "du": du,
        "unsupported": unknown,
        "jumps": sorted((int(u, 16), int(t, 16)) for u, t in rows(out, "BenchJump")),
        "recorded": sorted(x[0] for x in rows(out, "RecordedCycleEntry")),
        "active": selected,
        "exports": {
            f: sha(b"\n".join(sorted((out / (f + ".csv")).read_bytes().splitlines())))
            for f in ("TAC_Op", "TAC_Use", "TAC_Def", "IRFunctionCallReturn", "IRBlockEdge")
        },
    }


def run(raw, work, binary, env, depth, stage, limit=45, *, native_peak=False, prepare=None):
    inputs = work / "in"
    out = work / "out"
    inputs.mkdir()
    out.mkdir()
    start = time.monotonic()
    cpu = time.process_time()
    generate(inputs, raw, depth)
    after_facts = time.monotonic()
    counts = ()
    extra = {}
    if stage != "base":
        effect = execute(raw, stage)
        for name, blob in [("ExitOrigin", effect.origins), ("FrameExit", effect.frames)]:
            (inputs / (name + ".facts")).write_bytes(blob)
            extra[name] = sha(blob)
        (inputs / "RelativeUse.facts").write_bytes(effect.uses)
        counts = effect.counts
    certificate = prepare(inputs, raw) if prepare else None
    ready = time.monotonic()
    front_cpu = time.process_time() - cpu
    command = [binary, f"--facts={inputs}", f"--output={out}"]
    if native_peak:
        # A direct Python wait4 can inherit the launcher's peak across exec.
        # GNU time waits on the solver from a separate, small supervisor.
        command = ["/usr/bin/time", "-o", str(work / "native.rss"), "-f", "%M", *command]
    with (work / "log").open("wb") as stream:
        proc = subprocess.Popen(
            ["timeout", "-k", "3", str(limit), *command],
            cwd=work,
            env=env,
            stdout=stream,
            stderr=subprocess.STDOUT,
        )
        _, status, usage = os.wait4(proc.pid, 0)
        proc.returncode = os.waitstatus_to_exitcode(status)
    log = (work / "log").read_text(errors="replace")[-420:]
    cost = usage.ru_utime + usage.ru_stime
    result = {
        "sha256": sha(raw),
        "stage": stage,
        "rc": proc.returncode,
        "limit": limit,
        "depth": depth,
        "outcome": "ok"
        if not proc.returncode
        else "timeout"
        if proc.returncode == 124
        else "memory"
        if "alloc" in log
        else "error",
        "wall": time.monotonic() - start,
        "front": ready - start,
        "prepass": ready - after_facts,
        "cpu": front_cpu + cost,
        "host_cpu": cost,
        "rss": usage.ru_maxrss,
        "parent_hwm": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        "precomputed": counts,
        "inputs": extra,
    }
    if certificate is not None:
        result["certificate"] = certificate
    if not proc.returncode:
        if native_peak:
            result["native_rss"] = int((work / "native.rss").read_text())
        sizes = {k: int(v) for k, v in rows(out, "BenchSize")}
        if sizes["outputs"] >= 2_000_000 or sizes["pre_outputs"] >= 1_000_000:
            result.update(n=sizes, outcome="capped")
        else:
            result.update(observe(out, raw))
    elif proc.returncode != 124:
        result["log"] = log
    return result


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("binary", type=Path, help="native solver built with the --measure overlay")
    cli.add_argument("runtime", type=Path, help="hex runtime file")
    cli.add_argument("stage", choices=("base", "off", "width", "target", "all", "support"))
    cli.add_argument("--depth", type=int, default=20)
    cli.add_argument("--limit", type=int, default=45)
    args = cli.parse_args()
    repo = Path(__file__).resolve().parents[1]
    raw = bytes.fromhex(args.runtime.read_text().strip().removeprefix("0x").removeprefix("0X"))
    env = dict(os.environ, OMP_NUM_THREADS="1")
    env["LD_LIBRARY_PATH"] = os.pathsep.join(
        filter(None, [str(repo / "souffle-addon"), env.get("LD_LIBRARY_PATH")])
    )
    with tempfile.TemporaryDirectory() as tmp:
        r = run(raw, Path(tmp), args.binary.resolve(), env, args.depth, args.stage, args.limit)
    r["binary"] = sha(args.binary.read_bytes())
    print(json.dumps(r, sort_keys=True))


if __name__ == "__main__":
    main()
