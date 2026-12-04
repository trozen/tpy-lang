# The hand-written twins of a macro-built tuple rebinding: an
# `Optional[tuple]` local bound to a tuple literal, and a None-seeded one
# whose first value is a tuple literal.
from tpy import int32


def coord(a: int32, b: int32, s: str) -> tuple[int32, int32, str] | None:
    # Declared None, then rebound to a tuple literal.
    c: tuple[int32, int32, str] | None = None
    c = (a, b, s)  # tpyc: ok
    return c


def declared_from_literal(n: int32) -> None:
    # Declared from a tuple literal.
    t: tuple[int32, str] | None = (n, "y")  # tpyc: ok
    print("twins:", t)


def none_then_tuple(flag: bool, x: int32) -> None:
    # Seeded None, then a tuple literal of literal parts: its parts settle
    # at their default types as a first binding's do.
    t = None
    if flag:
        t = (1, "a")  # tpyc: ok
    elif x > 5:
        t = (x, "b")  # tpyc: ok
    print("twins:", t)


def none_then_tuple_returned(flag: bool) -> tuple[int32, str] | None:
    t = None
    if flag:
        t = (2, "c")  # tpyc: ok
    return t


def main() -> None:
    print("twins:", coord(1, 2, "x"))
    declared_from_literal(4)
    none_then_tuple(True, 0)
    none_then_tuple(False, 7)
    none_then_tuple(False, 0)
    print("twins:", none_then_tuple_returned(True), none_then_tuple_returned(False))
