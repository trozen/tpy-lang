# A select of two fresh readonly results at a mutable owning slot is refused
# at each arm (LANGUAGE_FEATURES.md "Readonly locals").
from tpy import Own, int32, readonly

class C:
    v: int32

    def __init__(self, v: int32) -> None:
        self.v = v

    def __copy__(self) -> Own["C"]:
        return C(self.v + 100)


def mkc(v: int32) -> Own[readonly[C]]:
    return C(v)


def takec(x: Own[C]) -> int32:
    return x.v


def f(c: bool) -> None:
    print(takec(mkc(2) if c else mkc(3)))  # tpyc: error(/Cannot pass readonly\[C\] as mutable C in argument 'x' -- use copy/)


f(True)
