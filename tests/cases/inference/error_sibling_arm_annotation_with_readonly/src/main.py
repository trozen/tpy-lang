# A `with` target writing a local a sibling arm declares `A` keeps the
# readonly of a `__enter__() -> readonly[A]` result, so a mutation through
# it is refused.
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
        with g as x:
            x.n += 1  # tpyc: error(/Cannot mutate readonly reference/)
    else:
        x: A = A(1)
    print(x.n)


f(True, Lender())
