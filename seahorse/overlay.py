"""Create a separate engine copy. The pinned source tree is never patched in place."""

from __future__ import annotations

import argparse
import shutil
from pathlib import Path

HERE = Path(__file__).resolve().parent


def replace_once(data, marker, replacement):
    if data.count(marker) != 1:
        raise ValueError(f"Unexpected Gigahorse rule layout for {marker!r}")
    return data.replace(marker, replacement)


def instrument(original):
    def rule(name):
        return (HERE / "logic" / (name + ".dl")).read_text()

    anchor = "PossibleCombinedNumberOfFunctionReturnsAndArguments(func, terminal, as(numArg"
    text = replace_once(original, anchor, rule("frame") + "\n" + anchor)
    anchor = "  PossibleFunctionalBlockPopAndStackDelta(func, terminal, _, prevPopDelta, prevStackDelta),"
    text = replace_once(text, anchor, anchor + "\n  !ProvenFrame(func,_,_),")
    anchor = ".comp FunctionalStackAnalysis {"
    text = replace_once(text, anchor, rule("port") + "\n" + anchor)
    anchor = "  FunctionalBlockInputContents(next, index, variable) :-\n    FunctionalBlockOutputContents(from, index, variable),"
    return replace_once(
        text, anchor, rule("propagate") + "\n" + anchor + "\n    !EntryOrigin(next,index,_),"
    )


def internal_constraints(text):
    rules = HERE / "logic"
    anchor = ".comp FunctionalStackAnalysis {"
    text = replace_once(
        text,
        anchor,
        (rules / "domain.dl").read_text() + "\n" + anchor + "\n" + (rules / "join.dl").read_text(),
    )
    return replace_once(
        text,
        "!EntryOrigin(next,index,_),",
        "!EntryOrigin(next,index,_), !IncompatibleEntry(next,index,variable),",
    )


def install(dest, *, baseline=False, measure=False, support=False):
    source = HERE.parent
    path = source / "logic/functions.dl"
    updated = path.read_text() if baseline else instrument(path.read_text())
    if support:
        if baseline:
            raise ValueError("baseline cannot include internal constraints")
        updated = internal_constraints(updated)
    dest.mkdir(parents=True, exist_ok=False)
    shutil.copytree(source / "logic", dest / "logic")
    shutil.copytree(source / "clientlib", dest / "clientlib")
    (dest / "souffle-addon").symlink_to(source / "souffle-addon", target_is_directory=True)
    (dest / "logic/functions.dl").write_text(updated)
    with (dest / "logic/main.dl").open("a") as stream:
        if not baseline:
            stream.write(
                '\n.output ExitSlot\n.output lastFunctional.EntryOrigin(IO="file",filename="AppliedOrigin.csv")\n'
            )
        if measure:
            stream.write("\n" + (HERE / "logic/measure.dl").read_text())
        if support:
            stream.write(
                '\n.output lastFunctional.IncompatibleEntry(IO="file",filename="IncompatibleEntry.csv")\n'
            )


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("destination", type=Path, help="new directory for a separate logic tree")
    cli.add_argument("--baseline", action="store_true", help="leave original stack rules untouched")
    cli.add_argument(
        "--measure",
        action="store_true",
        help="export the same evaluation relations on both engines",
    )
    cli.add_argument(
        "--support", action="store_true", help="enable experimental internal-use restrictions"
    )
    args = cli.parse_args()
    install(
        args.destination.resolve(),
        baseline=args.baseline,
        measure=args.measure,
        support=args.support,
    )
