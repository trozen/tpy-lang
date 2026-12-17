# A `with` target writing a local a sibling arm declares `A` meets the
# annotation: a `__enter__() -> readonly[A]` result is refused at the target
# (LANGUAGE_FEATURES "Readonly locals").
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
        with g as x:  # tpyc: error(/Cannot pass readonly\[A\] as mutable A in variable 'x' -- declare it 'readonly\[A\]'/)
            x.n += 1
    else:
        x: A = A(1)
    print(x.n)


f(True, Lender())
