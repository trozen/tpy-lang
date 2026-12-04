# Module- and class-level `_`: under `from __future__ import annotations`
# CPython leaves the annotations unevaluated, so `_` needs no binding.
from __future__ import annotations

from dataclasses import dataclass
from typing import ClassVar, Final

from tpy import StrView

W: Final[_] = 100  # tpyc: type(int32)
PAIR: Final[tuple[_, str]] = (1, "a")  # tpyc: type(/tuple\[int32, StrView\]/)
# A non-Final global: an annotated slot, so the `global` writer appends to it.
G: list[_] = [1]  # tpyc: type(/list\[int32\]/)

# A whole `_` global from a str / bytes view is the unannotated global: it
# owns its value (from a temporary's slice too), never a view of it. The
# ALL_CAPS lint warns as on the unannotated twin (`GC_T` below).
SRC = "  hello  "
GV: _ = SRC.strip()  # tpyc: type(str) warning(/ALL_CAPS variable 'GV' without Final/)
BSRC = b"abcdef"
GB: _ = BSRC[1:3]  # tpyc: type(bytes)


def fresh() -> bytes:
    return b"xyz"


GT: _ = fresh()[0:1]  # tpyc: type(bytes)


class Source:
    V: Final[StrView] = "efg"


# A whole `_` global declares what the unannotated `GC_T = Source.V` does.
GC: _ = Source.V  # tpyc: type(str) warning(/ALL_CAPS variable 'GC' without Final/)
GC_T = Source.V  # tpyc: warning(/ALL_CAPS variable 'GC_T' without Final/)
# A hole under `| None` from a view global is its spelled twin, `str | None`.
GO: _ | None = SRC.strip()  # tpyc: type(/str \| None/)
GO_T: str | None = SRC.strip()
# Read at module level: a function reading a `str | None` global is refused
# (BUGS.md#module-optional-str-global-reads-reject).
GO_R = str(GO) + "|" + str(GO_T)
# A str global whose storage is decided later fills the hole with its
# class, as at a function's local.
tmp = SRC.strip()
GO2: _ | None = tmp  # tpyc: type(/str \| None/)
GO2_R = str(GO2)


def push(v: int) -> None:
    global G
    G.append(v)


# A whole `_` global is still annotated: a function's `global` write of an
# int converts to its `float`, as at a spelled `bag_t: float`.
bag: _ = 2.5  # tpyc: type(float)
bag_t: float = 2.5


def bump_bag() -> None:
    global bag, bag_t
    bag = 3
    bag_t = 3


class Meter:
    # A mutable class constant deduced from its value.
    LIMIT: ClassVar[_] = 10
    # Instance fields filled from their defaults: `int32`, `int32 | None`.
    n: _ = 0
    o: _ | None = 5

    def __init__(self) -> None:
        pass


@dataclass
class Point:
    x: _ = 1
    y: _ | None = 2.5


def main() -> None:
    push(2)
    bump_bag()
    print("module annotated whole:", bag == 3, bag_t == 3)
    print("module:", W, PAIR, G)
    print("module views:", GV, GB, GT, GC, GC_T)
    print("module optional view:", GO_R, GO2_R)
    m = Meter()
    Meter.LIMIT += 1
    m.n += 1
    m.o = None
    print("class:", Meter.LIMIT, m.n, m.o)
    p = Point()
    q = Point(4, None)
    print("dataclass:", p.x, p.y, q.x, q.y)
