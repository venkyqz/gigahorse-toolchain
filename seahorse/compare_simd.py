"""Measure the same complete lifting pipeline with scalar and SIMD change masks.

Run on a bounded input panel. Both libraries stay loaded for all measured
programs and all modes. Every invocation creates a fresh Souffle database.
"""

from __future__ import annotations

import argparse
import ctypes
import gc
import itertools
import json
import math
import os
import random
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from dataclasses import asdict, dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bench
import matrix_stack
from ablate_stack import digest
from stack import CONFIG, HERE, Engine, hash_file


@dataclass(frozen=True)
class Clock:
    cpu: int
    wall: int

    @classmethod
    def read(cls):
        return cls(time.process_time_ns(), time.monotonic_ns())


@dataclass(frozen=True)
class Trial:
    kernel: str
    cpu: float
    wall: float
    exporter_cpu: float
    proof_cpu: float
    lift_cpu: float
    slots: int
    inspected: int
    proof_status: str
    inputs: str
    outputs: str
    tables: int


def compile_host(engine: Engine, souffle: Path, host: Path):
    """Build once. Never replace a previously loaded shared object."""
    root = engine.root
    spec = json.loads((root / "build.json").read_bytes())
    if spec["profile"] or spec["opt"] != "O3" or spec["cpp"] != hash_file(root / "solver.cpp"):
        raise ValueError("supply an unmodified, unprofiled O3 matrix build")
    for file, checksum in spec["native"].items():
        if checksum != hash_file(root / file):
            raise ValueError(f"changed native source {file}")
    if host.exists():
        raise FileExistsError(host)
    addon = (root / "engine/souffle-addon").resolve()
    subprocess.run(
        [
            "c++",
            "-std=c++17",
            "-O3",
            "-fPIC",
            "-shared",
            "-fopenmp",
            "-DRAM_DOMAIN_SIZE=64",
            "-DUSE_NCURSES",
            "-DUSE_LIBZ",
            "-DUSE_SQLITE",
            "-DSEAHORSE_PACKED",
            "-DSEAHORSE_FRAME",
            "-DSEAHORSE_READS",
            "-I",
            souffle.resolve().parent.parent / "include",
            "-I",
            root,
            HERE / "src/resident.cpp",
            root / "stack_summary.cpp",
            "-L",
            addon,
            f"-Wl,-rpath,{addon}",
            "-Wl,-z,now",
            "-lfunctors",
            "-lncurses",
            "-lz",
            "-lsqlite3",
            "-pthread",
            "-ldl",
            "-o",
            host,
        ],
        check=True,
    )


def tables(folder: Path):
    items = {
        f.name: bench.sha(b"\n".join(sorted(f.read_bytes().splitlines())))
        for f in folder.glob("*.csv")
    }
    if not all(k in items for k in ("TAC_Op.csv", "TAC_Def.csv", "TAC_Use.csv", "BenchSize.csv")):
        raise RuntimeError("incomplete TAC export")
    sizes = dict(bench.rows(folder, "BenchSize"))
    if int(sizes["outputs"]) >= 2_000_000 or int(sizes["pre_outputs"]) >= 1_000_000:
        raise RuntimeError("native relation cap reached")
    return len(items), digest(items)


class Resident:
    def __init__(self, engine: Engine, host: Path, kernels):
        self.depth = engine.depth
        self.widths = {k: matrix_stack.selected(k) for k in kernels}
        self.host = ctypes.CDLL(str(host.resolve()), mode=os.RTLD_NOW | os.RTLD_LOCAL)
        self.invoke = self.host.sea_run_resident
        self.invoke.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
        self.invoke.restype = ctypes.c_int

    def once(self, raw: bytes, arm: str, temp: Path) -> Trial:
        with tempfile.TemporaryDirectory(dir=temp) as d:
            work = Path(d)
            inp, out = work / "in", work / "out"
            inp.mkdir()
            out.mkdir()
            gc.collect()
            a = Clock.read()
            bench.generate(inp, raw, self.depth)
            b = Clock.read()
            report = matrix_stack.generate(inp, raw, kernel=arm)
            c = Clock.read()
            rc = self.invoke(os.fsencode(inp), os.fsencode(out))
            end = Clock.read()
            if rc or report["lanes"] != self.widths[arm]:
                raise RuntimeError("native lift failed or CPU dispatch changed")
            n, table_digest = tables(out)
            proofs = digest({p.name: hash_file(p) for p in inp.iterdir() if p.is_file()})
            return Trial(
                arm,
                (end.cpu - a.cpu) * 1e-9,
                (end.wall - a.wall) * 1e-9,
                (b.cpu - a.cpu) * 1e-9,
                (c.cpu - b.cpu) * 1e-9,
                (end.cpu - c.cpu) * 1e-9,
                report["candidates"],
                report["inspected"],
                report["status"],
                proofs,
                table_digest,
                n,
            )


def compare(rows, kernels):
    """Resample programs, keeping each program's repetitions together."""
    result = {}
    for attr in ("cpu", "wall", "exporter_cpu", "proof_cpu", "lift_cpu"):
        groups = {}
        for arm in kernels:
            groups[arm] = [
                statistics.fmean(getattr(t, attr) for t in r if t.kernel == arm) for r in rows
            ]
        values = {}
        for arm, totals in groups.items():
            baseline = groups["scalar"]
            logs = [math.log(b / a) for a, b in zip(baseline, totals, strict=True)]
            rng = random.Random(20261214)
            intervals = (
                sorted(
                    math.exp(statistics.fmean(rng.choices(logs, k=len(logs)))) for _ in range(10000)
                )
                if arm != "scalar"
                else [1.0] * 10000
            )
            values[arm] = {
                "sum_seconds": sum(totals),
                "paired_cpu_or_time_ratio": math.exp(statistics.fmean(logs)),
                "ci95": [intervals[249], intervals[9749]],
                "faster": sum(x < 0 for x in logs),
            }
        result[attr] = values
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("builds", type=Path)
    p.add_argument("runtime", type=Path, nargs="+")
    p.add_argument("--policy", choices=CONFIG, default="shrnkr")
    p.add_argument("--cpu", type=int, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument(
        "--host", type=Path, help="existing embedded library, defaults to resident.so in the build"
    )
    p.add_argument("--simd", choices=["avx2", "avx512", "both"], default="both")
    p.add_argument("--repeats", type=int, default=1, help="pairs of forward and reverse rounds")
    opts = p.parse_args()
    if opts.out.exists() or opts.repeats < 1 or opts.cpu not in os.sched_getaffinity(0):
        p.error("check output, repeat count and CPU affinity")
    os.sched_setaffinity(0, {opts.cpu})
    os.environ.update(OMP_NUM_THREADS="1", OMP_DYNAMIC="FALSE")
    engine = Engine.open(opts.builds / (opts.policy + "-matrix"), opts.policy, "matrix")
    so = opts.host or engine.root / "resident.so"
    if not so.exists():
        compiler = shutil.which("souffle")
        if opts.host or not compiler:
            p.error("provide an existing --host or a matching Souffle build environment")
        compile_host(engine, Path(compiler), so)
    kernels = ["scalar", *(["avx2", "avx512"] if opts.simd == "both" else [opts.simd])]
    orders = list(itertools.permutations(kernels))
    loads = []
    sys.addaudithook(lambda e, args: loads.append(str(args[0])) if e == "ctypes.dlopen" else None)
    worker = Resident(engine, so, kernels)
    loaded = len(loads)
    gc.disable()
    rows = {}
    with tempfile.TemporaryDirectory() as temp:
        for i, f in enumerate(opts.runtime):
            raw = bytes.fromhex(f.read_text().strip().removeprefix("0x").removeprefix("0X"))
            key = bench.sha(raw)
            if key in rows:
                p.error("duplicate runtime in input panel")
            warm = worker.once(raw, "scalar", Path(temp))
            samples = []
            for j in range(opts.repeats):
                order = orders[(i + j) % len(orders)]
                for arm in order + order[::-1]:
                    t = worker.once(raw, arm, Path(temp))
                    if len(loads) != loaded or (t.inputs, t.outputs, t.inspected) != (
                        warm.inputs,
                        warm.outputs,
                        warm.inspected,
                    ):
                        raise RuntimeError(f"library, proof or table discrepancy on {key} in {arm}")
                    samples.append(t)
            rows[key] = samples
    result = {
        "programs": len(rows),
        "pid": os.getpid(),
        "cpu": opts.cpu,
        "policy": opts.policy,
        "widths": worker.widths,
        "loads_before_warmup": loaded,
        "loads_after_timing": len(loads),
        "host": hash_file(so),
        "solver": hash_file(HERE / "build/slot_delivery.so"),
        "timing": compare(list(rows.values()), kernels),
        "trials": {k: [asdict(t) for t in group] for k, group in rows.items()},
    }
    opts.out.parent.mkdir(parents=True, exist_ok=True)
    with opts.out.open("x") as stream:
        json.dump(result, stream, indent=2, sort_keys=True)
    print(json.dumps({k: result["timing"][k] for k in ("cpu", "wall")}, indent=2))


if __name__ == "__main__":
    main()
