# A reassigned declaration from a module global, one section per reference
# kind, and a recursive alias's reference local in a closure.
from __future__ import annotations
from tpy import Array, Deref, Own, int32
from tplib import Box
from fixtures import P


class DR(Deref[P]):
    _inner: P

    def __init__(self, x: int32) -> None:
        self._inner = P(x)

    def __deref__(self) -> P:
        return self._inner


type Json = None | bool | int32 | str | list[Json]


def mk_json() -> Own[Json]:
    j: Json = [1, 2]
    return j


GD: dict[str, int32] = {"a": 1}
GS: set[int32] = {1, 2}
GB = bytearray(b"ab")
GA: Array[int32, 2] = [1, 2]
GR = DR(1)
GX = Box(P(1))


def dict_kind() -> None:
    s1 = {"b": 2}
    x = GD  # tpyc: ok
    x["z"] = 9
    x = s1
    x["y"] = 8
    print("dict_kind", len(GD), len(s1))


def set_kind() -> None:
    s1 = {5}
    x = GS  # tpyc: ok
    x.add(9)
    x = s1
    x.add(8)
    print("set_kind", len(GS), len(s1))


def bytearray_kind() -> None:
    s1 = bytearray(b"c")
    x = GB  # tpyc: ok
    x.append(9)
    x = s1
    x.append(8)
    print("bytearray_kind", len(GB), len(s1))


def array_kind() -> None:
    s1: Array[int32, 2] = [3, 4]
    x = GA  # tpyc: ok
    x[0] = 9
    x = s1
    x[1] = 8
    print("array_kind", GA[0], s1[1])


def deref_kind() -> None:
    s1 = DR(2)
    x = GR  # tpyc: ok
    x.n = 9
    x = s1
    x.n = 8
    print("deref_kind", GR.n, s1.n)


def generic_kind() -> None:
    s1 = Box(P(2))
    x = GX  # tpyc: ok
    x.get().n += 9
    x = s1
    x.get().n += 8
    print("generic_kind", GX.get().n, s1.get().n)


def wrapper_closure() -> None:
    s0 = mk_json()

    def inner() -> None:
        x = s0  # tpyc: ok
        if isinstance(x, list):
            x.append(9)
    inner()
    if isinstance(s0, list):
        print("wrapper_closure", len(s0))


def main() -> None:
    dict_kind()
    set_kind()
    bytearray_kind()
    array_kind()
    deref_kind()
    generic_kind()
    wrapper_closure()
