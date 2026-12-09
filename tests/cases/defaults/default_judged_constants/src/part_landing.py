# A constant read is kept only through lossless widenings of one kind;
# otherwise its folded value lands, at the default and at every fill.
from typing import Final
from tpy import int8, int32, int64, float32

F: Final[float] = 16777217.0
B: Final[int] = 5
K: Final[int32] = 7


# float -> float32 rounds the value once.
def rounded(x: float = float32(F), y: float = 0.0) -> float:  # tpyc: ok
    return x


# An int Final into a float is its value.
def of_big(x: float = float(B)) -> float:  # tpyc: ok
    return x


# An int Final at int8 is its value, which int8 holds.
def big_narrow(x: int8 = B) -> int8:  # tpyc: ok
    return x


# A widening constructor of a Final keeps the read.
def widened(x: int64 = int64(K)) -> int64:  # tpyc: ok
    return x


# A float parameter defaulted by an int32 constructor: a call filling it
# while passing `y` passes the float value, as the explicit argument does.
def fill_float(x: float = int32(2147483647), y: int32 = 0) -> float:  # tpyc: ok
    return x


def main() -> None:
    print("fill-float", float(fill_float()), float(fill_float(y=1)),
          float(fill_float(int32(2147483647), 1)))
    print("landing", rounded(), rounded(y=1.0), of_big(), big_narrow(),
          widened())
