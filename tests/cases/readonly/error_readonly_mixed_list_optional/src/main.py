# A list literal mixing a readonly element with an optional one names no
# annotation: `list[readonly[A | B | None]]` refuses the literal as well.
from tpy import Own, int32, readonly


class A:
    v: int32

    def __init__(self, v: int32) -> None:
        self.v = v


class B:
    v: int32

    def __init__(self, v: int32) -> None:
        self.v = v


def mk() -> Own[readonly[A]]:
    return A(1)


def maybe(c: bool) -> Own[B] | None:
    if c:
        return B(1)
    return None


def f(c: bool) -> None:
    xs = [mk(), maybe(c)]  # tpyc: error(/mixed types: element 2 is B \| None, but earlier elements are readonly\[A\]$/)
    print(len(xs))


f(True)
