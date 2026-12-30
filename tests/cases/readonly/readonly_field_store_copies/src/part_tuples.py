# A tuple field takes a readonly element as an object field takes a readonly
# object: a whole tuple, a literal and a tuple with one readonly element alike.
from tpy import Ptr, int32, readonly
from fixtures import Box


class Pair:
    f: tuple[Box, int32]
    o: tuple[Box | None, int32]

    def __init__(self, x: readonly[Box]) -> None:
        self.f = (x, 1)  # tpyc: warning(/copies Box into field \(tuple element 0\)/)
        self.o = (None, 0)


def whole(s: Pair, t: readonly[tuple[Box, int32]]) -> None:
    s.f = t  # tpyc: warning(/copies Box into field \(tuple element 0\)/)
    s.f[0].n = 40


def element(s: Pair, t: readonly[tuple[Box, int32]]) -> None:
    s.f = (t[0], 2)  # tpyc: warning(/copies Box into field \(tuple element 0\)/)
    s.f[0].n = 41


def one_readonly(s: Pair, t: tuple[readonly[Box], int32]) -> None:
    s.f = t  # tpyc: warning(/copies Box into field \(tuple element 0\)/)
    s.f[0].n = 42


def optional(s: Pair, x: readonly[Box]) -> None:
    s.o = (x, 3)  # tpyc: warning(/into field \(tuple element 0\)/)


class Linked:
    f: tuple[Box, Ptr[Box]]

    def __init__(self, p: Ptr[Box]) -> None:
        self.f = (Box(0), p)


def beside_pointer(s: Linked, x: readonly[Box], p: Ptr[Box]) -> None:
    # The pointer element is given a pointer, which it keeps; only `x` is copied.
    s.f = (x, p)  # tpyc: warning(/copies Box into field \(tuple element 0\)/)
    s.f[0].n = 43
    s.f[1].n = 44


def main() -> None:
    b = Box(1)
    s = Pair(b)
    s.f[0].n = 39
    print("tuple literal", s.f[0].n, b.n)
    whole(s, (b, 1))
    print("whole tuple", s.f[0].n, b.n)
    element(s, (b, 1))
    print("tuple element", s.f[0].n, b.n)
    one_readonly(s, (b, 1))
    print("one readonly element", s.f[0].n, b.n)
    optional(s, b)
    b.n = 2
    first = s.o[0]
    if first is not None:
        print("optional element", first.n, b.n)
    c = Box(3)
    beside_pointer(Linked(c), b, c)
    print("beside pointer", b.n, c.n)
