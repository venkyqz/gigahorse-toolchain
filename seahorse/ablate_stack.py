"""Benchmark the actual decompiler from bytecode export through TAC emission."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import statistics
import sys
import tempfile
from collections import Counter
from dataclasses import dataclass
from functools import partial
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bench
from matrix_stack import KERNELS, STAGES
from stack import CONFIG, INDEXED, SUPPORTED, Engine, environment
from stack_profile import read_profile, total

OBSERVATIONS = ("jumps", "du", "sig", "unsupported", "recorded", "exports", "n")


def digest(value):
    return hashlib.sha256(
        json.dumps(value, separators=(",", ":"), sort_keys=True).encode()
    ).hexdigest()


@dataclass(frozen=True)
class Run:
    engine: Engine
    env: dict[str, str]
    factored: bool = False
    variant: str = ""
    kernel: str = "auto"

    @classmethod
    def open(cls, builds, policy, mode, *, kernel="auto"):
        variant = mode
        factored = mode == "factored"
        if factored:
            mode = "relational"
        if mode in STAGES:
            mode = "matrix"
        engine = Engine.open(builds / f"{policy}-{mode}", policy, mode)
        return cls(
            engine,
            environment(engine.root / "engine"),
            factored or mode in SUPPORTED,
            variant,
            kernel,
        )

    def evaluate(self, code, limit, work, all_tables=False):
        prepare = None
        if self.engine.mode == "matrix":
            from matrix_stack import generate as masks

            prepare = partial(masks, stage=self.variant, kernel=self.kernel)
        elif self.factored:
            from choice_stack import generate

            prepare = partial(
                generate,
                projection="slots" if self.engine.mode in INDEXED else "conditional",
                protect=self.engine.mode == "protected",
            )
        elif self.engine.mode in ("guarded", "relational"):
            from guarded_stack import generate

            prepare = generate
        r = bench.run(
            code,
            work,
            str(self.engine.root / "solver"),
            self.env,
            self.engine.depth,
            "base",
            limit,
            native_peak=Path("/usr/bin/time").is_file(),
            prepare=prepare,
        )
        mode = self.variant or self.engine.mode
        r.update(policy=self.engine.policy, mode=mode, binary=self.engine.digest)
        if self.factored:
            from stack import HERE, hash_file

            lib = "slot_delivery.so" if self.engine.mode == "matrix" else "choice_stack.so"
            r["pre_solver"] = hash_file(HERE / "build" / lib)
        if r["outcome"] == "ok":
            if (work / "strata.tsv").is_file():
                r["profile"] = read_profile(work / "strata.tsv")
            r["answers"] = {n: digest(r[n]) for n in OBSERVATIONS}
            if all_tables:
                # The audit is outside the timed invocation in both arms.
                r["tables"] = {
                    p.name: bench.sha(b"\n".join(sorted(p.read_bytes().splitlines())))
                    for p in sorted((work / "out").glob("*.csv"))
                }
        return r


def compact(row):
    return {
        k: v
        for k, v in row.items()
        if k not in ("du", "jumps", "sig", "recorded", "active", "inputs", "precomputed")
    }


def audit(left, right, bounds=None):
    """Classify *changed* query facts using independent positives and optional may bounds."""
    if left["outcome"] != "ok" or right["outcome"] != "ok":
        return {"verdict": "coverage", "status": [left["outcome"], right["outcome"]]}
    tables = sorted(
        k
        for k in left.get("tables", {}).keys() | right.get("tables", {}).keys()
        if left.get("tables", {}).get(k) != right.get("tables", {}).get(k)
    )
    changed = {}
    counts = Counter()
    for name in ("jumps", "du"):
        if left["answers"][name] == right["answers"][name]:
            continue
        before, after = (set(map(tuple, r[name])) for r in (left, right))
        proof = (bounds or {}).get(name, {})
        lower = set(map(tuple, proof.get("observed", ())))
        upper = set(map(tuple, proof["possible"])) if "possible" in proof else None
        if upper is not None and not lower <= upper:
            raise ValueError("inconsistent truth bounds")
        facts = []
        for sign, delta in [("added", after - before), ("removed", before - after)]:
            for item in sorted(delta):
                if item in lower:
                    tag = "true"
                elif upper is not None and item not in upper:
                    tag = "false"
                else:
                    tag = "unknown"
                counts[sign + "_" + tag] += 1
                facts.append([sign, tag, list(item)])
        changed[name] = facts
    if counts["removed_true"] or counts["added_false"]:
        verdict = "regression"
    elif counts["removed_unknown"] or counts["added_unknown"]:
        verdict = "unresolved"
    elif counts["added_true"] or counts["removed_false"]:
        verdict = "precision_gain"
    elif tables or left["answers"] != right["answers"]:
        verdict = "other_change"
    else:
        verdict = "equal"
    return {"verdict": verdict, "counts": dict(counts), "changes": changed, "tables": tables}


def pair(code, runs, *, limit=45, round_id=0, all_tables=False, temporary=None, labels=None):
    key = bench.sha(code)
    order = sorted(runs, key=lambda mode: bench.sha(f"prefix-v1/{key}/{mode}".encode()))
    if round_id % 2:
        order.reverse()
    records = {}
    for name in order:
        with tempfile.TemporaryDirectory(dir=temporary) as d:
            records[name] = runs[name].evaluate(code, limit, Path(d), all_tables)
    bounds = (labels or {}).get(key)
    checks = {
        name: audit(records["off"], rec, bounds) for name, rec in records.items() if name != "off"
    }
    return {"sha256": key, "round": round_id, "order": order, "runs": records, "checks": checks}


def cost(pairs):
    logs = [math.log(y / x) for x, y in pairs if x > 0 and y > 0]
    return {
        "sum": [sum(x for x, _ in pairs), sum(y for _, y in pairs)],
        "positive_pairs": len(logs),
        "geomean": math.exp(statistics.fmean(logs)) if logs else None,
        "median": math.exp(statistics.median(logs)) if logs else None,
    }


def compare(records, arm):
    rows = [(r["runs"]["off"], r["runs"][arm]) for r in records]
    common = [(x, y) for x, y in rows if x["outcome"] == y["outcome"] == "ok"]
    fields = Counter()
    for x, y in common:
        for k in OBSERVATIONS:
            if x["answers"][k] != y["answers"][k]:
                fields[k] += 1
    mismatch = [x["sha256"] for x, y in common if x["answers"] != y["answers"]]
    return {
        "attempts": len(rows),
        "profile": [total([x[i] for x in common]) for i in (0, 1)],
        "common": len(common),
        "outcomes": Counter(x["outcome"] + "/" + y["outcome"] for x, y in rows),
        "changed": dict(fields),
        "mismatching_trials": mismatch,
        "query_verdicts": Counter(r["checks"][arm]["verdict"] for r in records if "checks" in r),
        "metrics": {
            k: cost([(x[k], y[k]) for x, y in common])
            for k in ("cpu", "wall", "host_cpu", "rss", "native_rss")
            if common and all(k in x and k in y for x, y in common)
        },
        "all_cpu": [sum(pair[i]["cpu"] for pair in rows) for i in (0, 1)],
        "failed_or_capped": [sum(pair[i]["outcome"] != "ok" for pair in rows) for i in (0, 1)],
    }


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("builds", type=Path)
    cli.add_argument("runtime", nargs="+", type=Path)
    cli.add_argument("--policy", choices=CONFIG, required=True)
    cli.add_argument(
        "--local-only",
        action="store_true",
        help="include a third arm replacing the local stage alone",
    )
    cli.add_argument(
        "--bit-packed", action="store_true", help="include the packed local representation"
    )
    cli.add_argument(
        "--packed-frame",
        action="store_true",
        help="include one-pass frame and selector composition",
    )
    cli.add_argument(
        "--guarded",
        action="store_true",
        help="include conditional delivery on top of the packed frame",
    )
    cli.add_argument(
        "--relational", action="store_true", help="transport the same guard to the functional stack"
    )
    cli.add_argument(
        "--factored", action="store_true", help="use signed choice rows with the relational build"
    )
    cli.add_argument(
        "--supported", action="store_true", help="preserve IR slot coverage after role assignment"
    )
    cli.add_argument(
        "--indexed", action="store_true", help="condition each surviving slot on its successor"
    )
    cli.add_argument(
        "--protected", action="store_true", help="protect possible direct operand bindings"
    )
    cli.add_argument(
        "--matrix", action="store_true", help="use slot masks and restore required direct reads"
    )
    cli.add_argument(
        "--matrix-stages",
        action="store_true",
        help="also run the same binary with local masks alone and with only edge restrictions",
    )
    cli.add_argument("--kernel", choices=KERNELS, default="auto")
    cli.add_argument("--all-tables", action="store_true")
    cli.add_argument(
        "--labels", type=Path, help="optional independent observations, keyed by runtime SHA-256"
    )
    cli.add_argument("--out", type=Path, required=True)
    cli.add_argument("--limit", type=int, default=45)
    cli.add_argument("--rounds", type=int, default=1)
    args = cli.parse_args()
    if args.rounds < 1 or args.limit < 1:
        cli.error("rounds and limit must be positive")
    if args.out.exists():
        cli.error("choose a new output path")
    modes = ("off", "local", "on") if args.local_only else ("off", "on")
    if args.bit_packed:
        modes = (*modes, "bits")
    if args.packed_frame:
        modes = (*modes, "fused")
    if args.guarded:
        modes = (*modes, "guarded")
    if args.relational:
        modes = (*modes, "relational")
    if args.factored:
        modes = (*modes, "factored")
    if args.supported:
        modes = (*modes, "supported")
    if args.indexed:
        modes = (*modes, "indexed")
    if args.protected:
        modes = (*modes, "protected")
    if args.matrix_stages:
        modes = (*modes, *STAGES)
    elif args.matrix:
        modes = (*modes, "matrix")
    configs = {name: Run.open(args.builds, args.policy, name, kernel=args.kernel) for name in modes}
    labels = json.loads(args.labels.read_bytes()) if args.labels else {}
    results = []
    for i in range(args.rounds):
        for file in args.runtime:
            code = bytes.fromhex(file.read_text().strip().removeprefix("0x").removeprefix("0X"))
            if not code:
                cli.error(f"empty bytecode {file}")
            report = pair(
                code,
                configs,
                limit=args.limit,
                round_id=i,
                all_tables=args.all_tables,
                labels=labels,
            )
            report["runs"] = {k: compact(v) for k, v in report["runs"].items()}
            results.append(report)
    summary = {name: compare(results, name) for name in modes if name != "off"}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("x") as out:
        json.dump(
            {"policy": args.policy, "summary": summary, "records": results},
            out,
            indent=2,
            sort_keys=True,
        )
    print(json.dumps(summary, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
