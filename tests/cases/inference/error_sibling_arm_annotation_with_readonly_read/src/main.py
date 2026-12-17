# A `with` target off a `__enter__() -> readonly[A]` beside the mutable
# `x: A` a sibling arm declares, used read-only: refused at the target, the
# annotation being the local's type (LANGUAGE_FEATURES "Readonly locals");
# `x: readonly[A]` is the escape.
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
        with g as x:  # tpyc: error(/Cannot pass readonly\[A\] as mutable A in variable 'x'/)
            print(x.n)
    else:
        x: A = A(1)
        print(x.n)


f(True, Lender())
f(False, Lender())
