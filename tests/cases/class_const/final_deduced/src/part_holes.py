# A `_` inside a constant's `Final[...]`: the spelled parts type their
# positions as in the spelled twin, at module and class level alike.
from __future__ import annotations

from typing import Final

from tpy import int64

# The spelled int64 types the second element: no BigInt warning.
WIDE: Final[tuple[_, int64]] = (1, 5000000000)  # tpyc: ok type(/tuple\[int32, int64\]/)


class Span:
    WIDE: Final[tuple[_, int64]] = (2, 6000000000)  # tpyc: ok


def main() -> None:
    print("holes:", WIDE[0], WIDE[1], Span.WIDE[0], Span.WIDE[1])
