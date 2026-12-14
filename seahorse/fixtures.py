"""Paired bytecode fixtures: identical argument/result behavior, different label lifetimes."""

from __future__ import annotations


def program(count: int, layout: str, split="none", mask=False):
    if split not in ("none", "boundary", "guard"):
        raise ValueError(split)
    if layout not in {"preload", "local", "inline"} or not 1 <= count <= 8:
        raise ValueError((count, layout))
    code = bytearray()
    offsets = {}
    patches = {}

    def label(name):
        offsets[name] = len(code)
        code.append(0x5B)

    def push(word):
        code.append(0x60)
        if isinstance(word, str):
            patches[len(code)] = word
            word = 0
        code.append(word)

    def go(name):
        push(name)
        code.append(0x56)

    def frame(i):
        push("land" + str(i))
        push(0)
        if split == "guard":
            push(1)
            push("continuation" + str(i))
            code.extend((0x57, 0xFE))
        if split != "none":
            label("continuation" + str(i))

    def payload():
        # ISZERO, POP on a disposable local word
        code.extend((0x15, 0x50))

    push(0)
    code.append(0x35)
    push(1)
    code.append(0x16)
    push("right")
    code.append(0x57)
    for side in ("left", "right"):
        if side == "right":
            label("right")
        push(side + "_return")
        push(11 if side == "left" else 22)
        go("entry")
        label(side + "_return")
        code.extend((0x15, 0x50, 0x00))
    label("entry")
    if layout == "preload":
        for i in reversed(range(count)):
            frame(i)
    for i in range(count):
        if layout == "inline":
            push(0)
            payload()
        else:
            if layout == "local":
                frame(i)
            push("shared")
            if mask:
                code.extend((0x63, 0xFF, 0xFF, 0xFF, 0xFF, 0x16))
            code.append(0x56)
            label("land" + str(i))
    offsets["outer_return"] = len(code) + 1
    code.extend((0x90, 0x56))
    if layout != "inline":
        label("shared")
        payload()
        offsets["shared_jump"] = len(code)
        code.append(0x56)
    for pc, name in patches.items():
        code[pc] = offsets[name]
    return bytes(code), offsets


def factorial():
    """The predeclared three-by-two-by-three-by-two study, including negative cases."""
    for count in (2, 4, 8):
        for layout in ("local", "preload"):
            for split in ("none", "boundary", "guard"):
                for mask in (False, True):
                    raw, labels = program(count, layout, split, mask)
                    yield f"{layout}-{split}-{int(mask)}-{count}", raw, labels


def main():
    import sys
    from pathlib import Path

    dest = Path(sys.argv[1])
    dest.mkdir(parents=True, exist_ok=False)
    for name, raw, _ in factorial():
        (dest / (name + ".hex")).write_text(raw.hex() + "\n")


if __name__ == "__main__":
    main()
