# A match capture of a fresh readonly result is readonly: writing through
# it is refused (LANGUAGE_FEATURES.md "Readonly locals").
from tpy import Own, int32, readonly

class A:
    v: int32

    def __init__(self, v: int32) -> None:
        self.v = v


def mk(v: int32) -> Own[readonly[A]]:
    return A(v)


def f() -> None:
    match mk(1):
        case x:
            x.v += 1  # tpyc: error(/Cannot mutate readonly reference/)
            print(x.v)


f()
