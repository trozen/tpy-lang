# An unannotated list of fresh readonly results holds them readonly: it is
# refused at a mutable `list[A]` parameter (LANGUAGE_FEATURES.md "Readonly locals").
from tpy import Own, int32, readonly

class A:
    v: int32

    def __init__(self, v: int32) -> None:
        self.v = v


def mk(v: int32) -> Own[readonly[A]]:
    return A(v)


def bump(xs: list[A]) -> None:
    xs[0].v += 1


def f() -> None:
    xs = [mk(1)]
    bump(xs)  # tpyc: error(/Type mismatch in argument 'xs': expected A, got readonly\[A\]/)
    print(xs[0].v)


f()
