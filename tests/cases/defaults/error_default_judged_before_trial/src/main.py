# A `Final` initializer calling a `@dispatch` function picks among its
# variants, each with a default computed at each call: picking the variant
# compiles (no crash), and the initializer is then refused as not a
# constant, since it calls a function (CPython: 7).
from typing import Final
from tpy import ValueType, dispatch, int32, int64


class One(ValueType):
    v: int32

    def __init__(self, v: int32) -> None:
        self.v = v


@dispatch
def two[T](a: T, b: T, n: int64, extra: One = One(1)) -> int32:
    return extra.v + 1


@dispatch
def two[T](a: T, b: T, n: int32, extra: One = One(2)) -> int32:
    return extra.v


v: Final[int32] = 7 if True else two[float](1, 1.5, 1)  # tpyc: error(/Final variable 'v' requires a compile-time constant initializer/)
print(v)
