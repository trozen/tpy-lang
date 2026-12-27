# `op=` writes its target, so it is refused on a readonly one even where the
# class has an `__add__` that only reads.
from __future__ import annotations
from tpy import Own, int32, readonly


class A:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n

    def __add__(self, k: int32) -> Own[A]:
        return A(self.n + k)

    def __iadd__(self, k: int32) -> A:
        self.n += k
        return self


def f() -> None:
    # An owned local: the C++ object itself is not const.
    a: readonly[A] = A(1)
    a += 1  # tpyc: error(/Operator '\+=' is not supported for readonly\[A\]/)
    print(a.n)


f()
