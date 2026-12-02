# A dunder result is checked by the value it holds, as CPython sees only that
# value: an Optional, a union or an Any result is valid when its active value
# is. A __len__ result's __index__ always runs. A truth test calls only the
# overload callable with no argument.
from enum import Enum, IntEnum
from typing import Any
from tpy import int32, readonly, dispatch, Own


class Num(IntEnum):
    ZERO = 0
    ONE = 1


class Col(Enum):
    RED = 1


class OptBool:
    def __init__(self, v: bool | None) -> None:
        self.v = v

    def __bool__(self) -> bool | None:  # tpyc: ok
        return self.v


class OptLen:
    def __init__(self, v: int32 | None) -> None:
        self.v = v

    def __len__(self) -> int32 | None:  # tpyc: ok
        return self.v


class UnionLen:
    def __init__(self, text: bool) -> None:
        self.text = text

    def __len__(self) -> int32 | str:  # tpyc: ok
        if self.text:
            return "x"
        return 2


class AnyNoneLen:
    def __len__(self) -> Any:
        return None


class ColLen:
    def __len__(self) -> Col:  # tpyc: warning(/returns 'Col', not an integer/)
        return Col.RED


class Boom:
    def __index__(self) -> str:
        print("vals index called")
        raise ValueError("stop")


class BoomLen:
    def __len__(self) -> Own[Boom]:
        return Boom()


class EnumIdx:
    def __init__(self, n: Num) -> None:
        self.n = n

    def __index__(self) -> Num:
        return self.n


class EnumIdxLen:
    def __init__(self, n: Num) -> None:
        self.n = n

    def __len__(self) -> Own[EnumIdx]:
        return EnumIdx(self.n)


class Ticks:
    n: int32

    def __init__(self) -> None:
        self.n = 0

    @readonly(False)
    def __index__(self) -> int32:
        # a mutating __index__ runs on the fresh result
        self.n += 1
        return self.n


class TicksLen:
    def __len__(self) -> Own[Ticks]:
        return Ticks()


class NoneIdx:
    def __index__(self) -> None:
        return None


class NoneIdxLen:
    def __len__(self) -> Own[NoneIdx]:
        return NoneIdx()


class Mixed:
    # only the zero-argument overload is the truth test
    @dispatch
    @readonly
    def __bool__(self) -> bool:
        return True

    @dispatch
    @readonly(False)
    def __bool__(self, n: int32) -> int32:  # tpyc: ok
        return n


class DefaultLen:
    # a parameter with a default still lets the test call it
    def __len__(self, n: int32 = 0) -> int32:
        return n


def mixed_readonly(m: readonly[Mixed]) -> str:
    if m:  # tpyc: ok
        return "t"
    return "f"


def type_error[T](tag: str, name: str, x: T) -> None:
    # the TypeError names the type of the value the dunder returned
    try:
        r = bool(x)
        print(tag, r)
    except TypeError as e:
        print(tag, "TypeError", name in str(e))


def by_value() -> None:
    print("vals opt bool", bool(OptBool(True)), bool(OptBool(False)))  # tpyc: ok
    print("vals opt len", bool(OptLen(2)), bool(OptLen(0)))
    print("vals union len", bool(UnionLen(False)))
    type_error("vals opt bool none", "NoneType", OptBool(None))
    type_error("vals opt len none", "NoneType", OptLen(None))
    type_error("vals union len str", "str", UnionLen(True))
    type_error("vals any len none", "NoneType", AnyNoneLen())
    type_error("vals enum len", "Col", ColLen())
    type_error("vals none index", "NoneType", NoneIdxLen())


def index_results() -> None:
    try:
        print(bool(BoomLen()))
    except ValueError:
        print("vals index ValueError")
    print("vals enum index", bool(EnumIdxLen(Num.ZERO)), bool(EnumIdxLen(Num.ONE)))
    print("vals mutating index", bool(TicksLen()))


def overloads() -> None:
    print("vals overload", bool(Mixed()), mixed_readonly(Mixed()), bool(DefaultLen()))


def main() -> None:
    by_value()
    index_results()
    overloads()
