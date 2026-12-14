"""Run one preset through the upstream driver, using an isolated compiled solver."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from matrix_stack import KERNELS, STAGES
from stack import CONFIG, GUARDED, SUPPORTED, TRANSPORT, Engine, environment


def run(
    engine: Engine,
    files: list[Path],
    dest: Path,
    limit: int,
    souffle: str,
    *,
    factored=False,
    stage="matrix",
    kernel="auto",
):
    if stage not in STAGES or kernel not in KERNELS:
        raise ValueError("unrecognized matrix stage or kernel")
    if factored and engine.mode not in TRANSPORT:
        raise ValueError("the factored solver needs an IR transport build")
    if not files or len({p.name for p in files}) != len(files):
        raise ValueError("provide runtime files with different names")
    if any(p.suffix != ".hex" or not p.is_file() for p in files):
        raise ValueError("expected existing runtime .hex files")
    dest = dest.resolve()
    home = engine.root / "engine"
    cache = engine.root / "cache"
    if (cache / "main.dl_compiled").resolve() != (engine.root / "solver").resolve():
        raise ValueError("run only the solver from this build")
    dest.mkdir(parents=True, exist_ok=False)
    args = [
        sys.executable,
        "-B",
        str(home / "gigahorse.py"),
        "--reuse_datalog_bin",
        "--disable_inline",
        "--disable_scalable_fallback",
        "--disable_precise_fallback",
        "--skip_sig_resolution",
        "--enable_limitsize",
        "--jobs",
        "1",
        "--context_depth",
        str(engine.depth),
        "--timeout_secs",
        str(limit),
        "--minimum_client_time",
        "1",
        "--cache_dir",
        str(cache),
        "--results_file",
        str(dest / "results.json"),
        "--working_dir",
        str(dest / "work"),
        "--souffle_bin",
        souffle,
        *[str(p.resolve()) for p in files],
    ]
    if engine.mode in GUARDED:
        script = "choice_stack.py" if factored or engine.mode in SUPPORTED else "guarded_stack.py"
        if engine.mode == "matrix":
            script = "matrix_stack.py"
        plugin = Path(__file__).resolve().with_name(script)
        if " " in str(plugin) or " " in sys.executable:
            raise ValueError("the upstream pre-client syntax requires a path without spaces")
        option = {"indexed": " slots", "protected": " protected"}.get(engine.mode, "")
        if engine.mode == "matrix":
            option = f" {stage} {kernel}"
        args[3:3] = ["--pre-client", f"{sys.executable} -BI {plugin}{option}"]
    subprocess.run(args, cwd=home, env=environment(home), check=True)
    results = json.loads((dest / "results.json").read_bytes())
    if len(results) != len(files):
        raise RuntimeError("the driver did not account for every input")
    return results


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("builds", type=Path)
    p.add_argument("runtime", type=Path, nargs="+")
    p.add_argument("--policy", choices=CONFIG, required=True)
    switch = p.add_mutually_exclusive_group(required=True)
    switch.add_argument("--with-seahorse", action="store_const", const="on", dest="mode")
    switch.add_argument("--without-seahorse", action="store_const", const="off", dest="mode")
    switch.add_argument("--local-only", action="store_const", const="local", dest="mode")
    switch.add_argument("--bit-packed", action="store_const", const="bits", dest="mode")
    switch.add_argument("--packed-frame", action="store_const", const="fused", dest="mode")
    switch.add_argument("--guarded", action="store_const", const="guarded", dest="mode")
    switch.add_argument("--relational", action="store_const", const="relational", dest="mode")
    switch.add_argument("--factored", action="store_const", const="factored", dest="mode")
    switch.add_argument("--supported", action="store_const", const="supported", dest="mode")
    switch.add_argument("--indexed", action="store_const", const="indexed", dest="mode")
    switch.add_argument("--protected", action="store_const", const="protected", dest="mode")
    for stage in STAGES:
        switch.add_argument(
            "--" + stage.replace("_", "-"), action="store_const", const=stage, dest="mode"
        )
    p.add_argument("--kernel", choices=KERNELS, default="auto")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--limit", type=int, default=45)
    p.add_argument("--souffle", default="souffle")
    options = p.parse_args()
    factored = options.mode == "factored"
    mode = "relational" if factored else options.mode
    if mode in STAGES:
        mode = "matrix"
    setup = Engine.open(options.builds / (options.policy + "-" + mode), options.policy, mode)
    run(
        setup,
        options.runtime,
        options.out,
        options.limit,
        options.souffle,
        factored=factored,
        stage=options.mode if mode == "matrix" else "matrix",
        kernel=options.kernel,
    )
