# A float32 constructor of an int folds where every conversion path gives
# one value; a Final float32 built from an int is read by `-F` defaults.
from typing import Final
from tpy import float32, int64

# 2**60 + 2**40: exact in a double, so one float32 whichever way.
N: Final[int64] = 1152922604118474752
NBIG: Final[int] = 1152922604118474752
F_I64: Final[float32] = int64(1152922604118474752)
F_BIG: Final[float32] = int(1152922604118474752)


def exact_i64(x: float32 = float32(int64(1152922604118474752))) -> float32:  # tpyc: ok
    return x


def exact_big(x: float32 = float32(int(1152922604118474752))) -> float32:  # tpyc: ok
    return x


# The literal, and the int64 and int Final reads, under the constructor.
def exact_lit(x: float32 = float32(1152922604118474752)) -> float32:  # tpyc: ok
    return x


def read_i64(x: float32 = float32(N)) -> float32:  # tpyc: ok
    return x


def read_big(x: float32 = float32(NBIG)) -> float32:  # tpyc: ok
    return x


# 2**53 + 1 rounds to 2**53 in a double, as the local does.
def double_i64(x: float = float(int64(9007199254740993))) -> float:  # tpyc: ok
    return x


def neg_i64(x: float32 = -F_I64) -> float32:  # tpyc: ok
    return x


def neg_big(x: float32 = -F_BIG) -> float32:  # tpyc: ok
    return x


# Past every float32: infinity, as the explicit conversion gives.
def pow200(x: float32 = float32(1 << 200)) -> float32:  # tpyc: ok
    return x


def main() -> None:
    print("float32", exact_i64() == float32(int64(1152922604118474752)),
          exact_big() == float32(int(1152922604118474752)),
          exact_i64(), exact_big())
    print("float32-read", exact_lit() == float32(1152922604118474752),
          read_i64() == float32(N), read_big() == float32(NBIG))
    d = float(int64(9007199254740993))
    print("float-double", double_i64(), d, double_i64() == d)
    print("float32-neg", neg_i64() == -F_I64, neg_big() == -F_BIG)
    print("float32-inf", pow200(), float32(1 << 200), pow200() == float32(1 << 200))
