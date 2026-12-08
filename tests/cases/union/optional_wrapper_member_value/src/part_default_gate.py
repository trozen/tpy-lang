# A member-value default beside a later defaulted parameter: the omitted
# call and the call that names only the later one agree (never `9 12`).
from typing import Final
from tpy import int32
from fixtures import Expr

ZERO: Final = int32(0)


# The subject: the fixed-int constructor spelling `int32(0)` of the default.
def g(x: Expr | None = int32(0), y: int32 = 1) -> int32:
    return (8 if x is None else 11) + y


def gz(x: Expr | None = ZERO, y: int32 = 1) -> int32:
    return (8 if x is None else 11) + y


class M:
    got: int32

    def __init__(self, x: Expr | None = int32(0), y: int32 = 1) -> None:
        self.got = (8 if x is None else 11) + y

    def m(self, x: Expr | None = int32(0), y: int32 = 1) -> int32:
        return (8 if x is None else 11) + y

    @classmethod
    def c(cls, x: Expr | None = 0) -> int32:
        return 8 if x is None else 11


class Sub(M):
    k: int32

    # `super().__init__()` with no argument takes the base's default.
    def __init__(self) -> None:
        super().__init__()
        self.k = 1


def main() -> None:
    print("gate free", g(), g(y=1), gz(), gz(y=1))  # tpyc: ok
    print("gate method", M().m(), M().m(y=1))  # tpyc: ok
    print("gate ctor", M().got, M(y=1).got)  # tpyc: ok
    print("gate classmethod", M.c())  # tpyc: ok
    print("gate super", Sub().got)  # tpyc: ok
