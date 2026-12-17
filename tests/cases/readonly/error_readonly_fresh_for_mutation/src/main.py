# The variable of a loop over a fresh readonly list is readonly: writing
# through it is refused (LANGUAGE_FEATURES.md "Readonly locals").
from tpy import Own, int32, readonly

class A:
    v: int32

    def __init__(self, v: int32) -> None:
        self.v = v


def mkl() -> Own[readonly[list[A]]]:
    return [A(1)]


def f() -> None:
    for x in mkl():
        x.v += 1  # tpyc: error(/Cannot mutate readonly reference/)
        print(x.v)


f()
