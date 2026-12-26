# A literal key of a subscript on a protocol receiver runs the `@dispatch`
# variant that takes the protocol's key type, as the call by name does.
from typing import Protocol
from tpy import Own, ValueType, dispatch, int32, int64

import part_loop_keys
import part_written_keys


class ByInt(Protocol):
    def __getitem__(self, k: int) -> str: ...


class ByStr(Protocol):
    def __getitem__(self, k: str) -> str: ...


class ByInt64(Protocol):
    def __getitem__(self, k: int64) -> str: ...


class ByKey[K](Protocol):
    def __getitem__(self, k: K) -> str: ...


class ToValue[V](Protocol):
    def __getitem__(self, k: int) -> V: ...


class ByUnion(Protocol):
    def __getitem__(self, k: int32 | str) -> str: ...


class IntOrFloat:
    @dispatch
    def __getitem__(self, k: int) -> str:
        return "int " + str(k)

    @dispatch
    def __getitem__(self, k: float) -> str:
        return "float " + str(k)


class StrOrBool:
    @dispatch
    def __getitem__(self, k: str) -> str:
        return "str " + k

    @dispatch
    def __getitem__(self, k: bool) -> str:
        return "bool " + str(k)


class WideOrNarrow:
    # The wide variant first: CPython's stub takes the first one for any int.
    @dispatch
    def __getitem__(self, k: int64) -> str:
        return "int64 " + str(k)

    @dispatch
    def __getitem__(self, k: int32) -> str:
        return "int32 " + str(k)


class UnionKey:
    def __getitem__(self, k: int32 | str) -> str:
        if isinstance(k, str):
            return "str " + k
        return "int " + str(k)


class Id(ValueType):
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


class ByOwnId(Protocol):
    def __getitem__(self, k: Own[Id]) -> int32: ...


class OwnIdKey:
    def __getitem__(self, k: Own[Id]) -> int32:
        return k.n * 10


def int_key(x: ByInt, n: int) -> None:
    # C++ prefers a `double` parameter for a bare `3`.
    print("int:", x[3], x[-1], x[2 + 3], x[n])


def str_key(x: ByStr, s: str) -> None:
    # C++ prefers a `bool` parameter for a bare `"ab"`.
    print("str:", x["ab"], x[s], x[s + "!"])


def int64_key(x: ByInt64) -> None:
    # C++ prefers the `int32` parameter for a bare `3`.
    print("int64:", x[3])


def generic_key(x: ByKey[int]) -> None:
    print("generic key:", x[3], x[-1])


def generic_value(x: ToValue[str]) -> None:
    print("generic value:", x[3], x[-1])


def union_key(x: ByUnion) -> None:
    print("union:", x[3], x["s"])


def walrus_key(x: ByInt) -> None:
    v = x[(k := 3)]
    print("walrus:", v, k)


def owned_value_key(x: ByOwnId) -> None:
    # A key that is no literal keeps its own form.
    a = Id(6)
    print("owned value:", x[a], a.n)


def main() -> None:
    int_key(IntOrFloat(), 4)
    str_key(StrOrBool(), "cd")
    int64_key(WideOrNarrow())
    generic_key(IntOrFloat())
    generic_value(IntOrFloat())
    union_key(UnionKey())
    walrus_key(IntOrFloat())
    owned_value_key(OwnIdKey())
    part_loop_keys.main()
    part_written_keys.main()


main()
