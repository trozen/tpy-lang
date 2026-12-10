# A `with` target off a `__enter__() -> readonly[A]` beside the mutable
# `x: A` a sibling arm declares, used read-only: the one pointer slot holds
# a read-only and a mutable object, refused at the read-only binding as
# every mixed slot is -- BUGS.md#hoist-const-from-name-wide-borrow-bit.
from tpy import int32, readonly


class A:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


class Lender:
    a: A

    def __init__(self) -> None:
        self.a = A(4)

    def __enter__(self) -> readonly[A]:
        return self.a

    def __exit__(self, et: None, ev: None, tb: None) -> None:
        pass


def f(c: bool, g: Lender) -> None:
    if c:
        with g as x:  # tpyc: error(/stmt\.with:decl\.reseat_source/)
            print(x.n)
    else:
        x: A = A(1)
        print(x.n)


f(True, Lender())
f(False, Lender())
