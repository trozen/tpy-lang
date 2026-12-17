# Positions: a method, a constructor, a comprehension, field paths -- a
# readonly field of a mutable owner and a field of a readonly holder -- and a
# return into `Any`.
from typing import Any, cast

from tpy import Own, int32, readonly

from fixtures import A, mk, take


class H:
    a: readonly[A]
    b: A

    def __init__(self, a: Own[A], b: Own[A]) -> None:
        self.a = a
        self.b = b

    # a method's readonly local
    def method(self) -> int32:
        p: readonly[A] = A(1)
        return take(p)  # tpyc: warning(/copies A into owned storage/)


class Holds:
    n: int32

    # a constructor's `Own[readonly[A]]` parameter at an owning sink
    def __init__(self, p: Own[readonly[A]]) -> None:
        self.n = take(p)  # tpyc: warning(/copies A into owned storage/)


# a comprehension over a readonly holder copies each element it stores.
def comprehension() -> int32:
    xs: readonly[list[A]] = [A(2), A(3)]
    ys = [x for x in xs]  # tpyc: warning(/copies A into owned storage/)
    return len(ys)


# `H.a` is held readonly, whoever owns `h`: its read is copied.
def field_of_mutable() -> int32:
    h = H(A(3), A(4))
    return take(h.a)  # tpyc: warning(/copies A into owned storage/)


# a field of a readonly holder is held readonly too.
def field_of_holder() -> int32:
    h: readonly[H] = H(A(5), A(6))
    return take(h.b)  # tpyc: warning(/copies A into owned storage/)


# a record holder returned into `Any`: a copy.
def box_return() -> Any:
    x = mk(23)
    return x  # tpyc: warning(/copies A into Any/)


def main() -> None:
    print("method", H(A(0), A(0)).method())
    print("constructor", Holds(A(7)).n)
    print("comprehension", comprehension())
    print("field of mutable", field_of_mutable())
    print("field of holder", field_of_holder())
    r = cast(A, box_return())
    r.v += 1
    print("box return", r.v)
