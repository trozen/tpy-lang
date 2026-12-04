# A bare `Final` (and `ClassVar`) takes its type from the value: each
# declaration below compiles exactly as its spelled twin (`Final[int32]`, ...).
import typing
from typing import Final, overload
from typing import Final as F

from tpy import int32

import part_alias
import part_class
import part_dataclass
import part_holes
import part_module_reads
import part_reads
import part_rebound_ctor
import part_underscore
from part_consts import STEP

W: Final = 100  # tpyc: type(int32)
S: Final = "hi"  # tpyc: type(StrView)
RATE: Final = 1.5  # tpyc: type(float)
ON: Final = True  # tpyc: type(bool)
PAIR: Final = (1, "a")  # tpyc: type(/tuple\[int32, StrView\]/)
A: Final = 3
# Reads the earlier deduced A.
B: Final = A + 1  # tpyc: type(int32)
# Every import spelling of Final is the same Final.
QUAL: typing.Final = 7  # tpyc: type(int32)
ALIASED: F = 8  # tpyc: type(int32)
# Outside int32, the literal is an int, warned as for an unannotated `BIG = ...`.
BIG: Final = 5000000000  # tpyc: warning(/inferring int/) type(BigInt)
NEG: Final = -4  # tpyc: type(int32)
# An integer true division is a float computed at program start (it may go
# through `int` on the way), bare or reading a deduced Final.
HALF: Final = 1 / 2  # tpyc: type(float)
QUOT: Final = A / 2  # tpyc: type(float)
# The spelled twin of HALF.
HALF_T: Final[float] = 1 / 2  # tpyc: ok


class Ratio:
    # The class constant twin.
    R: Final = A / 4  # tpyc: ok


# A parameter default naming a deduced Final.
def with_default(a: int, b: int = B) -> int:  # tpyc: ok
    return a + b


# A deduced Final as the default of a `typing.overload` implementation: the
# int32 copy takes it, the str copy's type does not.
@overload
def named(x: int32, k: int32 = 0) -> str: ...
@overload
def named(x: str, k: str = "") -> str: ...
def named(x: int32 | str, k: int32 | str = B) -> str:  # tpyc: ok
    return f"{x}/{k}"


# A deduced Final imported from another module, as a default.
def stepped(n: int, step: int = STEP) -> int:  # tpyc: ok
    return n + step


def main() -> None:
    print("module:", W, S, RATE, ON, A, B, QUAL, ALIASED, BIG, NEG)
    first, second = PAIR
    print("module tuple:", first, second)
    print("true division:", HALF, QUOT, Ratio.R, HALF * 2, HALF_T)
    print("default:", with_default(1))
    print("overload:", named(1), named("s", "t"))
    print("imported default:", stepped(10))
    part_class.main()
    part_dataclass.main()
    part_alias.main()
    part_holes.main()
    part_underscore.main()
    part_reads.main()
    part_module_reads.main()
    part_rebound_ctor.main()


main()
