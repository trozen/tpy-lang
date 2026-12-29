# What a truth test makes of a dunder's result, as CPython: a __bool__ must
# give a bool, a __len__ an integer (through __index__, one step); anything
# else raises TypeError at the test.
from enum import IntEnum
from typing import Any
from tpy import int32, char, copy, readonly, dispatch, Own


class Num(IntEnum):
    ZERO = 0
    ONE = 1


class IntLen(int):
    # int.__bool__ comes before the subclass's own __len__
    def __len__(self) -> int32:
        return 0


class EnumLen:
    # an IntEnum member is an integer
    def __len__(self) -> Num:  # tpyc: ok
        return Num.ONE


class CharLen:
    # a char is a one-character str, not an integer
    def __len__(self) -> char:  # tpyc: warning(/returns 'char', not an integer/)
        return char("a")


class AnyBool:
    # an Any holding a bool is a bool
    def __bool__(self) -> Any:  # tpyc: ok
        return False


class AnyLen:
    # an Any holding an integer is an integer
    def __len__(self) -> Any:  # tpyc: ok
        return 0


class NoneBool:
    def __bool__(self) -> None:  # tpyc: warning(/returns 'None', not bool/)
        return None


class Idx:
    def __init__(self, n: int32) -> None:
        self.n = n

    def __index__(self) -> int32:
        return self.n


class IdxLen:
    # a __len__ result read through its __index__
    def __init__(self, n: int32) -> None:
        self.n = n

    def __len__(self) -> Own[Idx]:
        return Idx(self.n)


class StrLen:
    def __len__(self) -> str:  # tpyc: warning(/returns 'str', not an integer/)
        return "x"


class NoneLen:
    def __len__(self) -> None:  # tpyc: warning(/returns 'None', not an integer/)
        return None


class GenBool[T]:
    # a type parameter may be bool: checked when tested
    v: T

    def __init__(self, v: T) -> None:
        # an open T may be a reference type, which the field copies
        self.v = v  # tpyc: warning(/may copy T into field/)

    def __bool__(self) -> Own[T]:  # tpyc: ok
        return copy(self.v)


class GenRoBool[T]:
    v: T

    def __init__(self, v: T) -> None:
        # an open T may be a reference type, which the field copies
        self.v = v  # tpyc: warning(/may copy T into field/)

    def __bool__(self) -> readonly[T]:  # tpyc: ok
        return self.v


class TwoBools:
    # one warning for the dunder, not one per overload
    @dispatch
    def __bool__(self) -> int32:  # tpyc: warning(/returns 'int32', not bool/)
        return 1

    @dispatch
    def __bool__(self, x: int32) -> int32:
        return x


def check[T](x: T) -> bool:
    return bool(x)


def int_subclass() -> None:
    n = IntLen(2)
    z = IntLen(0)
    print("res int sub", bool(n), not n, bool(z), check(n))
    if n:
        print("res int sub if")
    ns = [IntLen(2), IntLen(0)]
    # list() copies the filtered elements, where CPython's list shares them
    print("res int sub all", all(ns), any(ns), len(list(filter(None, ns))))  # tpyc: warning(/copies IntLen elements/)


def results() -> None:
    print("res enum len", bool(EnumLen()))
    print("res any bool", bool(AnyBool()), not AnyBool(), bool(AnyLen()), not AnyLen())
    print("res idx len", bool(IdxLen(0)), bool(IdxLen(3)))
    try:
        print(bool(CharLen()))
    except TypeError:
        print("res char len TypeError")
    try:
        print(bool(NoneBool()))
    except TypeError:
        print("res none bool TypeError")
    try:
        print(bool(StrLen()))
    except TypeError:
        print("res str len TypeError")
    try:
        print(bool(NoneLen()))
    except TypeError:
        print("res none len TypeError")
    print("res generic", bool(GenBool[bool](True)), bool(GenRoBool[bool](False)))
    try:
        print(bool(GenBool[int32](1)))
    except TypeError:
        print("res generic int TypeError")
    try:
        print(bool(TwoBools()))
    except TypeError:
        print("res two bools TypeError")


def nul_char() -> None:
    # a NUL char is a one-character str: true at every runtime position
    nul = char("\0")
    a: Any = nul
    cs: list[char] = []
    cs.append(nul)
    print("res nul", len(list(filter(None, cs))), check(nul), bool(a))


def main() -> None:
    int_subclass()
    results()
    nul_char()
