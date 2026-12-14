"""Build isolated, switchable local and global stack-analysis variants."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent
HOST = HERE.parent
sys.path.insert(0, str(HERE))
CONFIG = {
    "gigahorse": ("CallSiteContext", 1),
    "elipmoc": ("TransactionalContext", 8),
    "shrnkr": ("TransactionalWithShrinkingContext", 20),
}
INDEXED = ("indexed", "protected", "matrix")
SUPPORTED = ("supported", *INDEXED)
TRANSPORT = ("relational", *SUPPORTED)
GUARDED = ("guarded", *TRANSPORT)
FRAME = ("fused", *GUARDED)
PACKED = ("bits", *FRAME)
GLOBAL = ("on", *PACKED)
MODES = ("off", "local", *GLOBAL)


def hash_file(f):
    with Path(f).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def section(s, start, end, new):
    if s.count(start) != 1:
        raise ValueError(f"upstream marker changed {start!r}")
    i = s.index(start)
    j = s.index(end, i + len(start))
    return s[:i] + new + s[j:]


def local(source: str, *, fused=False, matrix=False) -> str:
    declarations = """.functor sea_read(number, number):number
.functor sea_step(number, number, number, number, number):number
.functor sea_prefix(number):number
"""
    rules = (HERE / "logic/stack_local.dl").read_text()
    if fused:
        declarations += """.functor sea_effect(number, number, number):number
.functor sea_need(number):number
.functor sea_height(number):number
.functor sea_limit(number):number
"""
        frame = (HERE / "logic/stack_frame.dl").read_text()
        if matrix:
            declarations += """.functor sea_demand(number,number):number
.functor sea_count(number):number
.functor sea_lane(number,number):number
"""
            frame = (
                frame[: frame.index("  .decl SHReadSpan(")]
                + (HERE / "logic/stack_reads.dl").read_text()
            )
        rules = section(
            rules,
            "  .decl SHAction(",
            "  LocalStackContents(s,as(i,StackIndex)",
            frame,
        )
        source = section(
            source,
            "  StatementStackDelta(stmt, delta) :-",
            "  BlockOutLocalStackContents(block, index, varOrIndex):-",
            "",
        )
        source = section(
            source, "  .decl StatementPopDelta(", "  // block-level stack behavior", ""
        )
    source = source.replace(".comp LocalAnalysis {", declarations + "\n.comp LocalAnalysis {", 1)
    source = section(
        source, "  // Variables unaffected by this instruction.", "  // Constant values.", ""
    )
    source = section(source, "  // DUP\n  LocalStackContents(", "  .decl NextStmtInBlock(", "")
    source = section(
        source,
        "  // General case\n  BeforeLocalStackContents(",
        "   /*\n   ***********\n   * Auxiliary relations: block/statement pop deltas",
        rules + "\n",
    )
    return source


def slot_gate(name, source, dest, variable, index):
    """The absence of a mask is permission to propagate this word."""
    prefix = f"{name}({source},{dest},{variable},{index}/64"
    return f"(!{prefix},_) ; {prefix},shm), ((shm bshru to_unsigned({index}%64)) band 1u) = 0u)"


def global_transfer(source: str, *, guarded=False, indexed=False, matrix=False) -> str:
    marker = "  .decl BlockOutputContents(context:"
    if source.count(marker) != 1:
        raise ValueError("unexpected output stack signature")
    stop = source.index("\n", source.index(marker))
    source = source[:stop] + " overridable" + source[stop:]
    start = source.index(".comp OptimizedGlobalAnalysis ")
    end = source.index("/**\n  Declared just so", start)
    body = source[start:end]
    marker = "  .override BlockInputContents"
    if body.count(marker) != 1:
        raise ValueError("unexpected global stack definition")
    revised = body.replace(marker, marker + "\n" + (HERE / "logic/stack_global.dl").read_text())
    if guarded:
        marker = "    AuxBlockOutputContentsJumpTarget(callerCtx, caller, index, variable),\n    BlockEdge(callerCtx, caller, calleeCtx, callee)."
        if revised.count(marker) != 1:
            raise ValueError("input propagation clause changed")
        guard = "!SHIncompatible(caller,callee,variable)"
        declarations = "  .decl SHIncompatible(b:Block,t:Block,v:Variable)\n"
        if matrix:
            declarations += "  .decl SHSlotMask(b:Block,t:Block,v:Variable,k:number,m:unsigned)\n"
            guard += ", " + slot_gate("SHSlotMask", "caller", "callee", "variable", "index")
            # The host plan applies to two positive atoms. The mask arm
            # has a third lookup. Let Souffle plan the two clauses separately.
            plan = revised.index(".plan 1:(2,1)", revised.index(marker))
            revised = revised[:plan] + revised[plan + len(".plan 1:(2,1)") :]
        elif indexed:
            declarations += "  .decl SHWrongSlot(b:Block,t:Block,i:StackIndex,v:Variable)\n"
            guard += ", !SHWrongSlot(caller,callee,index,variable)"
        revised = revised.replace(marker, marker[:-1] + ", " + guard + ".")
        revised = revised.replace(
            "  .override BlockInputContents",
            declarations + "  .override BlockInputContents",
        )
    return source + "\n" + revised.replace("OptimizedGlobalAnalysis", "SeaAnalysis") + "\n"


def transport(source: str, *, supported: bool, indexed=False, protected=False, matrix=False) -> str:
    """Carry edge restrictions into functional stack propagation before PHI insertion."""
    marker = (
        "    FunctionalBlockOutputContents(from, index, variable),\n    LocalBlockEdge(from, next)."
    )
    if source.count(marker) != 1:
        raise ValueError("functional stack propagation changed")
    guard = "!SHExcludedInIR(from,next,variable)"
    if matrix:
        guard += ", " + slot_gate("SHSlotMaskIR", "from", "next", "variable", "index")
    elif indexed:
        guard += ", !SHWrongSlotIR(from,next,index,variable)"
    strict = marker[:-1] + ", " + guard + "."
    if not supported:
        return source.replace(marker, strict)
    # Compute support in a lower stratum on the same IR. Both variants
    # use the same seeds and the same copy and frame-adjustment equations.
    start = source.index("  .decl FunctionalBlockInputContents(")
    last = "    CheckIsStackIndex(stackIndex).\n"
    end = source.index(last, start) + len(last)
    equations = source[start:end]
    if equations.count(marker) != 1:
        raise ValueError("unexpected functional stack component")
    witness = (
        equations.replace(marker, strict)
        .replace("BeforeFunctionCallFunctionalBlockOutputContents", "SHStrongBefore")
        .replace("FunctionalBlockInputContents", "SHStrongIn")
        .replace("FunctionalBlockOutputContents", "SHStrongOut")
    )
    if protected or matrix:
        base = (
            equations.replace("BeforeFunctionCallFunctionalBlockOutputContents", "SHBaseBefore")
            .replace("FunctionalBlockInputContents", "SHBaseIn")
            .replace("FunctionalBlockOutputContents", "SHBaseOut")
        )
        select = (HERE / "logic/stack_observations.dl").read_text()
        select += (
            HERE / ("logic/stack_required.dl" if matrix else "logic/stack_protected.dl")
        ).read_text()
        return source[:start] + witness + base + select + source[end:]
    relaxed = marker[:-1] + ", (" + guard + " ; !SHStrongIn(next,index,_))."
    return source[:start] + witness + equations.replace(marker, relaxed) + source[end:]


def prepare(engine: Path, addon: Path, mode: str):
    if mode not in MODES:
        raise ValueError(mode)
    if not all((addon / f).is_file() for f in ("libfunctors.so", "functor_includes.dl")):
        raise ValueError("provide the existing Souffle addon directory")
    if engine.exists():
        raise FileExistsError(engine)
    if any(engine.is_relative_to(HOST / d) for d in ("logic", "clientlib", "src", "souffle-addon")):
        raise ValueError("an isolated build directory is required")
    for d in ("logic", "clientlib"):
        shutil.copytree(HOST / d, engine / d)
    (engine / "souffle-addon").symlink_to(addon, target_is_directory=True)
    logic = engine / "logic"
    if mode != "off":
        path = logic / "local_components.dl"
        path.write_text(local(path.read_text(), fused=mode in FRAME, matrix=mode == "matrix"))
    if mode in GLOBAL:
        path = logic / "global_components.dl"
        path.write_text(
            global_transfer(
                path.read_text(),
                guarded=mode in GUARDED,
                indexed=mode in INDEXED,
                matrix=mode == "matrix",
            )
        )
        path = logic / "global.dl"
        if path.read_text().count("OptimizedGlobalAnalysis") != 2:
            raise ValueError("global instantiations changed")
        path.write_text(path.read_text().replace("OptimizedGlobalAnalysis", "SeaAnalysis"))
    with (logic / "main.dl").open("a") as out:
        out.write("\n" + (HERE / "logic/measure.dl").read_text())
        if mode in INDEXED:
            out.write("\n" + (HERE / "logic/stack_routes.dl").read_text())
            out.write(
                "\n"
                + (
                    HERE
                    / ("logic/stack_matrix.dl" if mode == "matrix" else "logic/stack_indexed.dl")
                ).read_text()
            )
            if mode in ("protected", "matrix"):
                out.write(
                    "\n.decl SHMayUse(pc:Statement, arg:StackIndex, origin:Statement)\n.input SHMayUse\n"
                )
        elif mode in GUARDED:
            out.write("\n" + (HERE / "logic/stack_support.dl").read_text())
        if mode in TRANSPORT:
            out.write("\n" + (HERE / "logic/stack_transport.dl").read_text())
            src = logic / "functions.dl"
            src.write_text(
                transport(
                    src.read_text(),
                    supported=mode in SUPPORTED,
                    indexed=mode in INDEXED,
                    protected=mode == "protected",
                    matrix=mode == "matrix",
                )
            )


def environment(engine):
    env = dict(os.environ, OMP_NUM_THREADS="1", PYTHONDONTWRITEBYTECODE="1")
    for key in ("LIBRARY_PATH", "LD_LIBRARY_PATH"):
        env[key] = os.pathsep.join(filter(None, [str(engine / "souffle-addon"), env.get(key)]))
    return env


def macros(engine, policy):
    context, _ = CONFIG[policy]
    return [
        f"GIGAHORSE_DIR={engine}",
        f"CONTEXT_SENSITIVITY={context}",
        f"PRE_CONTEXT_SENSITIVITY={context}",
        "BLOCK_CLONING=HeuristicBlockCloner",
        "GD_LAST_FUNCTIONAL=",
        "BULK_ANALYSIS=",
        "ENABLE_LIMITSIZE=",
    ]


def attach_driver(dest):
    """Use the host's precompiled-program switch with a private cache."""
    engine = dest / "engine"
    shutil.copyfile(HOST / "gigahorse.py", engine / "gigahorse.py")
    if not (engine / "src").exists():
        shutil.copytree(HOST / "src", engine / "src", ignore=shutil.ignore_patterns("__pycache__"))
    for name in (
        "clients",
        "tac_gen_config.json",
        "PublicFunctionSignature.facts",
        "EventSignature.facts",
        "ErrorSignature.facts",
    ):
        if (HOST / name).exists() and not (engine / name).exists():
            (engine / name).symlink_to(HOST / name, target_is_directory=(HOST / name).is_dir())
    cache = dest / "cache"
    cache.mkdir(exist_ok=True)
    exe = cache / "main.dl_compiled"
    if not exe.is_symlink():
        exe.symlink_to("../solver")
    if exe.resolve() != (dest / "solver").resolve():
        raise ValueError("unexpected compiled solver")


@dataclass(frozen=True)
class Engine:
    root: Path
    policy: str
    mode: str
    digest: str
    depth: int

    @classmethod
    def open(cls, folder: Path, policy: str, mode: str):
        folder = folder.resolve()
        metadata = json.loads((folder / "build.json").read_bytes())
        if (metadata["policy"], metadata["mode"], metadata["depth"]) != (
            policy,
            mode,
            CONFIG[policy][1],
        ):
            raise ValueError("unexpected policy, stage or depth")
        if metadata["binary"] != hash_file(folder / "solver"):
            raise ValueError("solver differs from the build")
        if metadata["functors"] != hash_file(folder / "engine/souffle-addon/libfunctors.so"):
            raise ValueError("functors differ from the build")
        return cls(folder, policy, mode, metadata["binary"], metadata["depth"])


def build(dest, addon, policy, mode, souffle, opt, profile=False):
    begin = time.monotonic()
    if dest.exists():
        raise FileExistsError(f"build directory already exists: {dest}")
    engine = dest / "engine"
    prepare(engine, addon, mode)
    native = []
    if mode != "off":
        sources = ["stack_summary.cpp", "stack_prefix.hpp"]
        if mode in PACKED:
            sources.append("stack_bits.hpp")
        if mode in FRAME:
            sources.append("stack_frame.hpp")
        if mode == "matrix":
            sources.append("stack_reads.hpp")
        for name in sources:
            frozen = dest / name
            shutil.copyfile(HERE / "src" / name, frozen)
            native.append(frozen)
    env = environment(engine)
    spec = engine / "logic/main.dl"
    defines = macros(engine, policy)
    code = dest / "solver.cpp"
    data = subprocess.check_output(
        ["cpp", "-P", *("-D" + v for v in defines), spec], env=env, cwd=engine
    )
    digest = hashlib.sha256(data).hexdigest()
    with (dest / "generate.log").open("w") as log:
        subprocess.run(
            [souffle, "-w", "-j", "1", "-M", " ".join(defines), "-L", addon, "-g", code, spec],
            check=True,
            cwd=engine,
            stdout=log,
            stderr=subprocess.STDOUT,
            env=env,
        )
    if profile:
        from stack_profile import rewrite

        instrumented, _, _ = rewrite(code.read_text())
        code.write_text(instrumented)
    print("generated", policy, mode, round(time.monotonic() - begin, 1), flush=True)
    flags = [
        "-std=c++17",
        "-fopenmp",
        "-" + opt,
        "-DRAM_DOMAIN_SIZE=64",
        "-DUSE_NCURSES",
        "-DUSE_LIBZ",
        "-DUSE_SQLITE",
    ]
    if mode in PACKED:
        flags.append("-DSEAHORSE_PACKED")
    if mode in FRAME:
        flags.append("-DSEAHORSE_FRAME")
    if mode == "matrix":
        flags.append("-DSEAHORSE_READS")
    binary = dest / "solver"
    with (dest / "compile.log").open("w") as log:
        subprocess.run(
            [
                "c++",
                *flags,
                "-I",
                souffle.parent.parent / "include",
                code,
                *(f for f in native if f.suffix == ".cpp"),
                "-L",
                addon,
                "-lfunctors",
                "-lncurses",
                "-lz",
                "-lsqlite3",
                "-pthread",
                "-ldl",
                "-o",
                binary,
            ],
            check=True,
            cwd=engine,
            env=env,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
    meta = {
        "policy": policy,
        "mode": mode,
        "profile": profile,
        "depth": CONFIG[policy][1],
        "logic": digest,
        "cpp": hash_file(code),
        "native": {f.name: hash_file(f) for f in native},
        "opt": opt,
        "binary": hash_file(binary),
        "souffle": hash_file(souffle),
        "functors": hash_file(addon / "libfunctors.so"),
        "compiler": subprocess.check_output(["c++", "-dumpfullversion"], text=True).strip(),
        "seconds": time.monotonic() - begin,
    }
    (dest / "build.json").write_text(json.dumps(meta, indent=2) + "\n")
    attach_driver(dest)
    print("built", policy, mode, round(meta["seconds"], 1), flush=True)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("destination", type=Path)
    cli.add_argument("--policy", choices=CONFIG, required=True)
    cli.add_argument("--seahorse", choices=MODES, required=True)
    cli.add_argument("--addon", type=Path, default=HOST / "souffle-addon")
    cli.add_argument("--souffle", type=Path, default=shutil.which("souffle"))
    cli.add_argument("--opt", choices=["O0", "O3"], default="O3")
    cli.add_argument(
        "--profile", action="store_true", help="time generated strata and input/output separately"
    )
    args = cli.parse_args()
    if not args.souffle:
        cli.error("souffle was not found")
    build(
        args.destination.resolve(),
        args.addon.resolve(),
        args.policy,
        args.seahorse,
        args.souffle.resolve(),
        args.opt,
        args.profile,
    )


if __name__ == "__main__":
    main()
