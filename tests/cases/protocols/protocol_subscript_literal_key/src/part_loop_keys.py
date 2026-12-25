# A key read from a loop variable over a literal list: sema types it as the
# first element's literal, the key holds each element's own value.
from typing import Protocol
from tpy import dispatch, int8, int32, int64


class ByInt(Protocol):
    def __getitem__(self, k: int) -> str: ...


class ByInt8(Protocol):
    def __getitem__(self, k: int8) -> str: ...


class ByInt64(Protocol):
    def __getitem__(self, k: int64) -> str: ...


class IntOrFloat:
    @dispatch
    def __getitem__(self, k: int) -> str:
        return "int " + str(k)

    @dispatch
    def __getitem__(self, k: float) -> str:
        return "float " + str(k)


class WideOrInt8:
    # The variant TPy runs first: CPython's stub takes the first that holds
    # the value.
    @dispatch
    def __getitem__(self, k: int32) -> str:
        return "int32 " + str(k)

    @dispatch
    def __getitem__(self, k: int8) -> str:
        return "int8 " + str(k)


class Int64OrInt32:
    @dispatch
    def __getitem__(self, k: int64) -> str:
        return "int64 " + str(k)

    @dispatch
    def __getitem__(self, k: int32) -> str:
        return "int32 " + str(k)


class IntOrInt64:
    @dispatch
    def __getitem__(self, k: int) -> str:
        return "int " + str(k)

    @dispatch
    def __getitem__(self, k: int64) -> str:
        return "int64 " + str(k)


def int_beside_float(x: ByInt) -> None:
    for y in [1, 200]:
        # C++ prefers the `float` variant for a bare `int32_t` key.
        print("loop int:", x[y], x[y + 1], x[-y])
        v = x[(z := y)]
        print("  walrus:", v, z)


def int8_beside_int32(x: ByInt8) -> None:
    for y in [1, 200]:
        # 200 stays 200: no int8 holds it, so the key goes as the int32 it
        # is and the int32 variant runs, for 1 as well
        # (BUGS.md#loop-literal-elem-read-unchecked).
        print("loop int8:", x[y], x[y + 1], x[-y])
        v = x[(z := y)]
        print("  walrus:", v, z)


def int64_beside_int32(x: ByInt64) -> None:
    for y in [1, 200]:
        # Every int32 fits an int64: the key is handed over as one.
        print("loop int64:", x[y], x[y + 1], x[-y])
        v = x[(z := y)]
        print("  walrus:", v, z)


def in_comprehension(x: ByInt8, w: ByInt64) -> None:
    # The int8 and the int64 rule at a comprehension's variable.
    print("comprehension:", [x[y] for y in [1, 200]], [w[y] for y in [1, 200]])


def big_first(x: ByInt) -> None:
    for y in [3000000000, 1]:
        # The variable is an `int` already: it is passed bare.
        print("loop big:", x[y])


def main() -> None:
    int_beside_float(IntOrFloat())
    int8_beside_int32(WideOrInt8())
    int64_beside_int32(Int64OrInt32())
    in_comprehension(WideOrInt8(), Int64OrInt32())
    big_first(IntOrInt64())
