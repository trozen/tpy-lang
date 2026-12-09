# Constant reads as defaults: a bare same-class or module Final, a bytes
# literal and a str Final in an owned field, a NUL-bearing str field, a
# widening constructor of a Final, a Final class constant read through its
# class.
from typing import Final
from tpy import int32, int64, float32

M: Final[int32] = 11
S: Final[str] = "hi"
HALF: Final[float] = 0.5


class Cfg:
    K: Final[int32] = 4


class N:
    LIMIT: Final[int32] = 6
    a: int32 = LIMIT  # tpyc: ok
    b: int32 = M  # tpyc: ok
    c: bytes = b"xy"  # tpyc: ok
    s: str = S  # tpyc: ok
    t: str = "a\0b"  # tpyc: ok
    w: int64 = int64(M)  # tpyc: ok
    k: int32 = Cfg.K  # tpyc: ok

    def __init__(self) -> None:
        pass


def widened(x: int64 = int64(M), y: int32 = 0) -> int64:  # tpyc: ok
    return x + y


# A float32 constructor of a float Final narrows its value once.
def half(x: float32 = float32(HALF)) -> float32:  # tpyc: ok
    return x


def main() -> None:
    n = N()
    print("named", n.a, n.b, n.c, n.s, len(n.t), n.w, n.k, widened(),
          widened(y=1), half())
