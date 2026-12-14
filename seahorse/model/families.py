"""Two families parameterized by simultaneous future demand for branch labels."""

from __future__ import annotations


def pending(n, mode):
    if not 1 <= n <= 16 or mode not in ("select", "drain"):
        raise ValueError
    raw = bytearray()
    labels = {}
    pending = {}

    def push(x):
        raw.append(97)
        if isinstance(x, str):
            pending[len(raw)] = x
            x = 0
        raw.extend(x.to_bytes(2, "big"))

    def label(k):
        labels[k] = len(raw)
        raw.append(91)

    def choose(i, dest):
        push(32 * i)
        raw.append(53)
        push(dest)
        raw.append(87)

    def go(dest):
        push(dest)
        raw.append(86)

    for i in range(n):
        choose(i, f"right{i}")
        push("A" + (str(i) if mode == "drain" else ""))
        go(f"join{i}")
        label(f"right{i}")
        push("B" + (str(i) if mode == "drain" else ""))
        label(f"join{i}")
    if mode == "select":
        for j in range(n - 1):
            choose(n + j, f"read{j}")
        for j in reversed(range(n)):
            label(f"read{j}")
            raw.extend((128 + j, 86))
        for k in ("A", "B"):
            label(k)
            raw.append(0)
    else:
        raw.append(86)
        for i in reversed(range(n)):
            for k in ("A", "B"):
                label(k + str(i))
                raw.append(86 if i else 0)
    for pc, k in pending.items():
        raw[pc : pc + 2] = labels[k].to_bytes(2, "big")
    return bytes(raw)
