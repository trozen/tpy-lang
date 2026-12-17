# An unannotated list of fresh readonly results holds them readonly: a write
# through an element is refused (LANGUAGE_FEATURES.md "Readonly locals").
from tpy import Own, int32, readonly


class A:
    v: int32

    def __init__(self, v: int32) -> None:
        self.v = v


def mk(v: int32) -> Own[readonly[A]]:
    return A(v)


def f() -> None:
    xs = [mk(1)]
    xs[0].v += 1  # tpyc: error(/Cannot mutate readonly reference/)
    print(xs[0].v)


f()
