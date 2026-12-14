"""Exact local stack summaries for a pointwise may analysis.

For a move of displacement d the bit at output j selects input j-d.
Masks belonging to a fresh definition name its output positions.
Reachability is external to these transfer functions. An inactive
edge never contributes its writes, including on a zero-height stack.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Set
from dataclasses import dataclass

from deferred import Transfer

Terms = tuple[tuple[int, int], ...]


def shift(mask: int, delta: int) -> int:
    return mask << delta if delta >= 0 else mask >> -delta


def canonical(items: Iterable[tuple[int, int]]) -> Terms:
    cells: dict[int, int] = {}
    for k, bits in items:
        if bits:
            cells[k] = cells.get(k, 0) | bits
    return tuple(sorted(cells.items()))


def union(left: Terms, right: Terms) -> Terms:
    """Linear union of sorted mask tables. A shared offset needs a single OR."""
    out = []
    i = j = 0
    while i < len(left) and j < len(right):
        a, x = left[i]
        b, y = right[j]
        if a == b:
            out.append((a, x | y))
            i += 1
            j += 1
        elif a < b:
            out.append(left[i])
            i += 1
        else:
            out.append(right[j])
            j += 1
    out.extend(left[i:])
    out.extend(right[j:])
    return tuple(out)


@dataclass(frozen=True, slots=True)
class Summary:
    width: int
    moves: Terms
    writes: Terms

    @classmethod
    def compile(cls, t: Transfer) -> Summary:
        moves = []
        writes = []
        full = (1 << t.width) - 1
        if abs(t.delta) < t.width:
            tail = (full ^ ((1 << len(t.prefix)) - 1)) & shift(full, t.delta)
            if tail:
                moves.append((t.delta, tail))
        for out, src in enumerate(t.prefix):
            if src is None or src >= t.width:
                continue
            if src < 0:
                writes.append((src, 1 << out))
            else:
                moves.append((out - src, 1 << out))
        return cls(t.width, canonical(moves), canonical(writes))

    @classmethod
    def identity(cls, width: int) -> Summary:
        return cls(width, ((0, (1 << width) - 1),) if width else (), ())

    def _compatible(self, other: Summary):
        if self.width != other.width:
            raise ValueError("incompatible index bounds")

    def image(self, bits: int) -> int:
        result = 0
        if bits:
            for d, outputs in self.moves:
                result |= shift(bits, d) & outputs
        return result

    def pull(self, outputs: int) -> int:
        inputs = 0
        for d, mask in self.moves:
            inputs |= shift(mask & outputs, -d)
        return inputs

    def local(self, active: Set[int]) -> int:
        result = 0
        for v, bits in self.writes:
            if v in active:
                result |= bits
        return result

    def instantiate(self, inputs: Mapping[int, int], active: Set[int]) -> dict[int, int]:
        """A reference interface. Each input value maps to its occupied positions."""
        result = {v: m for v, m in self.writes if v in active}
        for v, mask in inputs.items():
            outputs = self.image(mask)
            if outputs:
                result[v] = result.get(v, 0) | outputs
        return result

    def join(self, other: Summary) -> Summary:
        """Both transfers must be applied to the same input and observation port."""
        self._compatible(other)
        if self == other:
            return self
        return Summary(
            self.width,
            union(self.moves, other.moves),
            union(self.writes, other.writes),
        )

    def compose(self, before: Summary) -> Summary:
        """Return this transfer after 'before', including intermediate stack clipping."""
        self._compatible(before)
        if not self.moves:
            return self
        if len(self.moves) == 1:
            b, y = self.moves[0]
            # Translation preserves order and cannot coalesce distinct shifts.
            result = tuple((a + b, z) for a, x in before.moves if (z := shift(x, b) & y))
        else:
            result = canonical(
                (a + b, shift(x, b) & y) for a, x in before.moves for b, y in self.moves
            )
        inherited = tuple((v, z) for v, m in before.writes if (z := self.image(m)))
        return Summary(self.width, result, union(self.writes, inherited))

    def fuse(self, before: Summary) -> Summary | None:
        """Admit only a non-expanding update schedule, after checking path eligibility.

        One evaluation needs no more shift-and-mask terms than the first step
        would have scanned. A refusal leaves the two original transfers intact.
        """
        self._compatible(before)
        if len(self.moves) <= 1:
            return self.compose(before)
        return None

    def restricted(self, outputs: int) -> Summary:
        """Only forget coordinates which are dead for every intended consumer."""

        def mask(rows):
            return tuple((k, v & outputs) for k, v in rows if v & outputs)

        return Summary(self.width, mask(self.moves), mask(self.writes))
