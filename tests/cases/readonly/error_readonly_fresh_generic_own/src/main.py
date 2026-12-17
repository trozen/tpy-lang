# A fresh readonly result at a generic `Own[T]` parameter whose `T` is
# readonly is refused for now (BUGS.md#generic-own-readonly-fresh-refused).
from tpy import Own, int32, readonly

class A:
    v: int32

    def __init__(self, v: int32) -> None:
        self.v = v


def mk(v: int32) -> Own[readonly[A]]:
    return A(v)


def f() -> None:
    xs: list[readonly[A]] = []
    xs.append(mk(1))  # tpyc: error(/a generic Own\[T\] parameter does not keep a readonly T readonly yet/)
    print(xs[0].v)


f()
