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


def paired(n):
    """Each diamond creates two correlated non-label producers, later consumed singly."""
    if not 1 <= n <= 255:
        raise ValueError
    code = bytearray()
    for i in range(n):
        pc = len(code)
        # A fresh calldata word selects one arm. The two choices supply
        # distinct, nonzero non-destinations. Same signature, distinct origins.
        code.append(0x61)
        code.extend((32 * i).to_bytes(2, "big"))
        code.extend((0x35, 0x61))
        code.extend((pc + 16).to_bytes(2, "big"))
        code.extend((0x57, 0x60, 1, 0x60, 2, 0x61))
        code.extend((pc + 21).to_bytes(2, "big"))
        code.extend((0x56, 0x5B, 0x60, 3, 0x60, 4, 0x5B))
    code.extend([0x50] * (2 * n))
    code.append(0)
    return bytes(code)


def correlated(n):
    """Each branch leaves two correlated labels, used by successive jumps."""
    if not 1 <= n <= 128:
        raise ValueError
    raw = bytearray()
    labels = {}
    offsets = []

    def push(k):
        raw.append(97)
        if isinstance(k, str):
            offsets.append((len(raw), k))
            k = 0
        raw.extend(k.to_bytes(2, "big"))

    def label(k):
        labels[k] = len(raw)
        raw.append(91)

    # Each pair dispatches to a block that consumes the other label.
    # The two data destinations then rejoin at the next pair.
    for i in range(n):
        push(32 * i)
        raw.append(53)
        push(f"right{i}")
        raw.append(87)
        push(f"leftData{i}")
        push(f"leftJump{i}")
        push(f"join{i}")
        raw.append(86)
        label(f"right{i}")
        push(f"rightData{i}")
        push(f"rightJump{i}")
        label(f"join{i}")
    raw.append(86)
    for i in reversed(range(n)):
        for arm in ("left", "right"):
            label(f"{arm}Jump{i}")
            raw.append(86)
            label(f"{arm}Data{i}")
            raw.append(86 if i else 0)
    for pc, k in offsets:
        raw[pc : pc + 2] = labels[k].to_bytes(2, "big")
    return bytes(raw)


def reused_test(*, independent=False, negate=False, same_target=False, hops=0):
    """Two branches choose both a destination and an ordinary payload."""
    if not 0 <= hops <= 8:
        raise ValueError
    raw = bytearray()
    labels = {}
    requests = {}

    def push(k):
        raw.append(96)
        if isinstance(k, str):
            requests[len(raw)] = k
            k = 0
        raw.append(k)

    def mark(k):
        labels[k] = len(raw)
        raw.append(91)

    push(0)
    raw.extend((53, 128))
    push("right")
    raw.append(87)
    for side in (0, 1):
        if side:
            mark("right")
        if independent:
            raw.append(80)
            push(32)
            raw.append(53)
        push("dest0" if same_target else f"dest{side}")
        push(8 + side)
        raw.append(145)
        if negate:
            raw.append(21)
        for j in range(hops):
            name = f"h{side}_{j}"
            push(name)
            raw.append(86)
            mark(name)
        push("join")
        raw.append(86)
    mark("join")
    push("taken")
    raw.append(87)
    for i in (0, 1):
        if i:
            mark("taken")
        raw.extend((129, 21, 80, 86))
    for i in (0, 1):
        mark(f"dest{i}")
        raw.extend((21, 80, 0))
    for i, name in requests.items():
        raw[i] = labels[name]
    return bytes(raw)


def consumed_choices(n):
    """Both arms consume one independent condition and deliver the same suffix."""
    if not 1 <= n <= 512:
        raise ValueError
    code = bytearray()

    def push(k):
        code.append(97)
        code.extend(k.to_bytes(2, "big"))

    for i in range(n):
        push(32 * i)
        code.append(53)
    for _ in range(n):
        pc = len(code)
        push(pc + 8)
        code.append(87)
        push(pc + 13)
        code.append(86)
        code.append(91)
        push(pc + 13)
        code.append(86)
        code.append(91)
    code.append(0)
    return bytes(code)


def permuted_payloads(exchange=False):
    """Identical edge/source and slot/source marginals, different joint deliveries."""
    first, second = (145, 144) if exchange else (144, 145)
    # Both arms preserve the same three words. The branch selects which
    # permutation is paired with each of two control destinations.
    raw = bytearray.fromhex("600160026003600035601257")
    raw.extend((first, 96, 0, 96, 0, 86, 91, second, 96, 0))
    raw[16] = len(raw)
    raw.extend((91, 86))
    for patch in (14, 21):
        raw[patch] = len(raw)
        raw.append(91)
        raw.extend((21, 80) * 3)
        raw.append(0)
    return bytes(raw)
