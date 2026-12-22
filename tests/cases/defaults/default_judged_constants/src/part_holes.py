# A field's `_` takes the type its default's expression has, from the
# constructor its name resolves to; each hole beside its spelled twin.
from __future__ import annotations
from typing import Final
import shades.sub
import tpy
from tpy import int32, int64
from tpy import int64 as i64
from tpy import int64 as float

type First[A, B] = A


class H:
    h: _ = -int64(5)  # tpyc: ok
    h2: int64 = -int64(5)
    hw: _ = i64(2)  # tpyc: ok
    hw2: int64 = i64(2)
    hb: _ = b"ab"  # tpyc: ok
    hb2: bytes = b"ab"
    # An alias dropping every `_` takes the default as the spelled twin.
    v: First[int32, _] = -(-5)  # tpyc: ok
    K: Final[int32] = 3
    # A constant of the class body, bare or as an operand.
    hk: _ = K  # tpyc: ok
    hn: _ = -K  # tpyc: ok
    # A module-qualified constructor.
    hq: _ = tpy.int64(5)  # tpyc: ok
    # An enum member read through a bare `import pkg.sub`, which binds `pkg`.
    he: _ = shades.sub.Color.BLUE  # tpyc: ok
    # A bare field takes the class its constructor resolves to, whatever
    # name it is imported as: `float` is int64 here, so no double rounds it.
    hf = float(9007199254740993)  # tpyc: ok
    hf2: _ = float(9007199254740993)

    def __init__(self) -> None:
        pass


def main() -> None:
    h = H()
    print("holes", h.h, h.h2, h.hw, h.hw2, h.hb, h.hb2, h.v, h.hk, h.hn,
          h.hq, h.hf, h.hf2, h.he == shades.sub.Color.BLUE)
