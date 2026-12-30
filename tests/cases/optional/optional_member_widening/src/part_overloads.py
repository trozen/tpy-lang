# A @dispatch set called with an Optional picks the variant the plain type
# picks. Each set declares that variant first, as the CPython stub needs.
from typing import Iterable
from tpy import Own, dispatch, int8, int16, int32, int64, uint8


# the exact variant beats the widened one
@dispatch
def exact(v: int32 | None) -> str:
    return "int32"
@dispatch
def exact(v: int64 | None) -> str:
    return "int64"


# the nearer of two widened ones
@dispatch
def nearer(v: int64 | None) -> str:
    return "int64"
@dispatch
def nearer(v: int | None) -> str:
    return "int"
@dispatch
def nearer(v: float | None) -> str:
    return "float"


# a widened Optional is a match: the other argument decides, as for plain types
@dispatch
def other_decides(v: int64 | None, k: int64) -> str:
    return "int64, int64"
@dispatch
def other_decides(v: int32 | None, k: float) -> str:
    return "int32, float"


# both arguments widen: the Optional counts one step, as the plain number does
@dispatch
def both(x: int16 | None, y: uint8) -> str:
    return "int16, uint8"
@dispatch
def both(x: int8 | None, y: int16) -> str:
    return "int8, int16"


@dispatch
def both_plain(x: int16, y: uint8) -> str:
    return "int16, uint8"
@dispatch
def both_plain(x: int8, y: int16) -> str:
    return "int8, int16"


def widened_twice(x: int8 | None, p: int8, y: uint8) -> None:
    print("both", both(x, y), both_plain(p, y))  # tpyc: ok


# behind a protocol an Optional element counts as its number does: `int32` to
# `int` is no cheaper for being Optional
@dispatch
def crossed(xs: Iterable[int32 | None], ys: Iterable[int32]) -> str:
    return "int32, int32"
@dispatch
def crossed(xs: Iterable[int | None], ys: Iterable[int8]) -> str:
    return "int, int8"


@dispatch
def tied(xs: Iterable[int32 | None], ys: Iterable[int16]) -> str:
    return "int32, int16"
@dispatch
def tied(xs: Iterable[int | None], ys: Iterable[int8]) -> str:
    return "int, int8"


def protocols(xs: list[int32 | None], ys: list[int8]) -> None:
    print("protocol", crossed(xs, ys), tied(xs, ys))  # tpyc: ok


def numbers(a: int32 | None, b: int8 | None, k: int64) -> None:
    print("exact", exact(a), exact(b))  # tpyc: ok
    print("nearer", nearer(a), nearer(b))  # tpyc: ok
    print("other decides", other_decides(a, k))  # tpyc: ok


class A:
    n: int32

    def __init__(self, n: int32):
        self.n = n


class B(A):
    def __init__(self, n: int32):
        super().__init__(n)


class C(B):
    def __init__(self, n: int32):
        super().__init__(n)


# classes rank by their distance, over two levels and over three
@dispatch
def two(v: B | None) -> str:
    return "B"
@dispatch
def two(v: A | None) -> str:
    return "A"


@dispatch
def three(v: C | None) -> str:
    return "C"
@dispatch
def three(v: B | None) -> str:
    return "B"
@dispatch
def three(v: A | None) -> str:
    return "A"


# beside another upcast the summed distance decides, as for the plain classes
@dispatch
def beside(x: A | None, y: C) -> str:
    return "A, C"
@dispatch
def beside(x: B | None, y: A) -> str:
    return "B, A"


@dispatch
def beside_plain(x: A, y: C) -> str:
    return "A, C"
@dispatch
def beside_plain(x: B, y: A) -> str:
    return "B, A"


def make(c: bool) -> Own[C] | None:
    if c:
        return C(1)
    return None


def classes(c: C | None, b: B | None) -> None:
    print("two", two(c), two(b))  # tpyc: ok
    print("three", three(c))  # tpyc: ok
    print("beside", beside(b, C(1)), beside_plain(B(1), C(1)))  # tpyc: ok
    # an owned Optional ranks as a borrowed one
    o = make(True)
    print("owned", two(o), two(make(False)), three(o))  # tpyc: ok


# inside a tuple the subclass distance does not count: the other argument's
# distance decides, with no Optional anywhere
@dispatch
def tuple_numbers(t: tuple[int8, int64], v: B) -> str:
    return "int8, B"
@dispatch
def tuple_numbers(t: tuple[int32, int64], v: A) -> str:
    return "int32, A"


@dispatch
def tuple_classes(t: tuple[A, int32], v: B) -> str:
    return "tuple A, B"
@dispatch
def tuple_classes(t: tuple[B, int32], v: A) -> str:
    return "tuple B, A"


def tuples(c: C, k: int32) -> None:
    print("tuple", tuple_numbers((7, k), c))  # tpyc: ok
    print("tuple", tuple_classes((c, 7), c))  # tpyc: ok


def main() -> None:
    numbers(1, 2, 3)
    numbers(None, None, 3)
    widened_twice(1, 1, 2)
    classes(C(1), B(2))
    classes(None, None)
    tuples(C(3), 99)
    protocols([2], [1])
