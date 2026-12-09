# A union slot's default lands in the member its expression names, also
# when a call omitting it fills it.
from typing import Final
from tpy import int32, int64, float32

L: Final[int32] = 3


def kind(x: int32 | int64) -> str:
    return "int64" if isinstance(x, int64) else "int32"


def pick(x: int32 | int64 = int64(L), y: int32 = 0) -> str:  # tpyc: ok
    return kind(x)


class F:
    # The initializer lands in the int64 member (the generated C++ pins it).
    u: int32 | int64 = int64(9)  # tpyc: ok

    def __init__(self) -> None:
        pass


def wide_kind(x: float32 | int32) -> str:
    return "float32" if isinstance(x, float32) else "int32"


# An int literal lands in the union member the explicit argument does
# (int32), holding 16777217 where float32 would round it.
def exact(x: float32 | int32 = 16777217, y: int32 = 0) -> str:  # tpyc: ok
    return f"{wide_kind(x)} {x}"


class G:
    # The field default and its `self.g = v` twin land alike, in the int32
    # member (the generated C++ pins both; a value-union field is not read
    # back yet, BUGS.md#value-union-field-read-rejects).
    u: float32 | int32 = 16777217  # tpyc: ok
    g: float32 | int32

    def __init__(self) -> None:
        self.g = 16777217


def main() -> None:
    F()
    print("union", pick(), pick(y=1))
    # The default, the keyword fill and the explicit argument agree.
    print("union-param", exact(), exact(y=1), exact(16777217))
    G()
