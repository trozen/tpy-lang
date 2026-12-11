# Per-call defaults reading an import-cycle peer's constant, built into a
# class of this module: each is filled at the call, here and in the peer.
# (A peer's class passed whole is refused, written or defaulted:
# BUGS.md#cycle-peer-record-rvalue-arg-rejects.)
from typing import Protocol
from tpy import ValueType, int64, make_default
import cyc_b


class Side(ValueType):
    n: int64

    def __init__(self, n: int64) -> None:
        self.n = n


def area(w: Side = Side(cyc_b.Pt.ORIGIN), h: Side = Side(5)) -> int64:  # tpyc: ok
    return w.n * h.n


class Ruler:
    def __init__(self) -> None:
        pass

    # a method default reading the peer
    def length(self, w: Side = Side(cyc_b.Pt.ORIGIN)) -> int64:  # tpyc: ok
        return w.n * 2


class Shape(Protocol):
    def size(self) -> int64: ...


class Mark:
    a: int64 | str

    # all-defaulted with an optional protocol parameter: the zero-argument
    # constructor passes `a`, the peer's constant, at its union slot
    def __init__(self, a: int64 | str = cyc_b.Pt.ORIGIN,
                 s: Shape | None = None) -> None:  # tpyc: ok
        self.a = a


def main() -> None:
    print("cycle", area(), area(Side(2)), cyc_b.doubled_area(), Ruler().length())
    print("mark", make_default[Mark]().a, Mark("m").a)
