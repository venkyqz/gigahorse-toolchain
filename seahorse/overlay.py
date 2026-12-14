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


def install(dest):
    source = HERE.parent
    path = source / "logic/functions.dl"
    updated = instrument(path.read_text())
    dest.mkdir(parents=True, exist_ok=False)
    shutil.copytree(source / "logic", dest / "logic")
    shutil.copytree(source / "clientlib", dest / "clientlib")
    (dest / "souffle-addon").symlink_to(source / "souffle-addon", target_is_directory=True)
    (dest / "logic/functions.dl").write_text(updated)
    with (dest / "logic/main.dl").open("a") as stream:
        stream.write(
            '\n.output ExitSlot\n.output lastFunctional.EntryOrigin(IO="file",filename="AppliedOrigin.csv")\n'
        )


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("destination", type=Path, help="new directory for a separate logic tree")
    install(cli.parse_args().destination.resolve())
