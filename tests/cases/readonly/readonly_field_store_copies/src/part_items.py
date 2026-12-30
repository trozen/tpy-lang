# The same rule at a container element and an `Own` parameter: a readonly
# object is copied, itself or as a part of a tuple.
from typing import Iterator
from tpy import Array, Own, Ptr, int32, readonly
from tplib import ArrayList
from fixtures import Box


class Keeper:
    kept: Box

    def __init__(self) -> None:
        self.kept = Box(0)

    def __setitem__(self, i: int32, v: Own[Box]) -> None:
        self.kept = v


def in_list(xs: list[Box], x: readonly[Box]) -> None:
    xs[0] = x  # tpyc: warning(/copies Box into container/)
    xs[0].n = 70


def in_dict(d: dict[str, Box], x: readonly[Box]) -> None:
    d["k"] = x  # tpyc: warning(/copies Box into container/)
    d["k"].n = 71


def in_array(xs: Array[Box, 1], x: readonly[Box]) -> None:
    xs[0] = x  # tpyc: warning(/copies Box into container/)
    xs[0].n = 72


def in_array_list(xs: ArrayList[Box, 2], x: readonly[Box]) -> None:
    xs[0] = x  # tpyc: warning(/copies Box into container/)
    xs[0].n = 87


def in_own_setitem(k: Keeper, x: readonly[Box]) -> None:
    # The user's `__setitem__` takes its own object too.
    k[0] = x  # tpyc: warning(/copies Box into container/)
    k.kept.n = 73


def generic[T](xs: list[T], x: readonly[T]) -> None:
    xs[0] = x  # tpyc: warning(/may copy T into container/)


def get_result(e: dict[str, Box], d: readonly[dict[str, Box]],
               other: readonly[Box]) -> None:
    e["k"] = d.get("a", other)  # tpyc: warning(/copies Box into container/)
    e["k"].n = 75


def whole_tuple(xs: list[tuple[Box, int32]],
                t: readonly[tuple[Box, int32]]) -> None:
    xs[0] = t  # tpyc: warning(/copies Box into container \(tuple element 0\)/)
    xs[0][0].n = 76


def tuple_in_list(xs: list[tuple[Box, int32]], x: readonly[Box]) -> None:
    xs[0] = (x, 1)  # tpyc: warning(/copies Box into container \(tuple element 0\)/)
    xs[0][0].n = 77


def tuple_in_dict(d: dict[str, tuple[Box, int32]], x: readonly[Box]) -> None:
    d["k"] = (x, 1)  # tpyc: warning(/copies Box into container \(tuple element 0\)/)
    d["k"][0].n = 78


def tuple_append(xs: list[tuple[Box, int32]], x: readonly[Box]) -> None:
    xs.append((x, 1))  # tpyc: warning(/copies Box into owned storage \(argument 'object' tuple element 0\)/)
    xs[1][0].n = 79


def nested_append(xs: list[tuple[int32, tuple[Box, int32]]],
                  x: readonly[Box]) -> None:
    xs.append((1, (x, 2)))  # tpyc: warning(/copies Box into owned storage \(tuple element 1.0\)/)
    xs[0][1][0].n = 80


def bump(t: Own[tuple[Box, int32]]) -> int32:
    t[0].n = 81
    return t[0].n


def tuple_argument(x: readonly[Box]) -> int32:
    return bump((x, 1))  # tpyc: warning(/copies Box into owned storage \(argument 't' tuple element 0\)/)


def beside_pointer(xs: list[tuple[Box, Ptr[Box]]], x: readonly[Box],
                   p: Ptr[Box]) -> None:
    # The pointer element is given a pointer, which it keeps.
    xs.append((x, p))  # tpyc: warning(/copies Box into owned storage \(argument 'object' tuple element 0\)/)
    xs[0][0].n = 82
    xs[0][1].n = 83


def tuple_yield(x: readonly[Box]) -> Iterator[Own[tuple[Box, int32]]]:
    yield (x, 1)  # tpyc: warning(/copies Box into/)


def last_use_item(xs: list[Box], p: readonly[Box]) -> int32:
    # `z` is at its last use, but `q` still names the object: a copy, no move.
    z = p
    q = z
    xs[0] = z  # tpyc: warning(/copies Box into container/)
    xs[0].n = 84
    return q.n


def last_use_tuple(xs: list[tuple[Box, int32]], p: readonly[Box]) -> int32:
    z = p
    q = z
    xs.append((z, 1))  # tpyc: warning(/copies Box into owned storage/)
    xs[-1][0].n = 85
    return q.n


def inferred_list(x: readonly[Box]) -> int32:
    # The list's number is not settled when the tuple is appended.
    ts = [(Box(0), 0)]
    ts.append((x, 1))  # tpyc: warning(/copies Box into owned storage/)
    ts[1][0].n = 88
    return ts[1][0].n


def empty_list(x: readonly[Box]) -> int32:
    # The list takes its element type from the append: its own, mutable copy.
    ts = []
    ts.append((x, 1))  # tpyc: warning(/copies Box into owned storage/)
    ts[0][0].n = 89
    return ts[0][0].n


def main() -> None:
    b = Box(1)
    xs = [Box(0)]
    in_list(xs, b)
    print("list", xs[0].n, b.n)
    d: dict[str, Box] = {}
    in_dict(d, b)
    print("dict", d["k"].n, b.n)
    arr: Array[Box, 1] = [Box(0)]
    in_array(arr, b)
    print("array", arr[0].n, b.n)
    al = ArrayList[Box, 2]()
    al.append(Box(0))
    in_array_list(al, b)
    print("array list", al[0].n, b.n)
    k = Keeper()
    in_own_setitem(k, b)
    print("own setitem", k.kept.n, b.n)
    generic(xs, b)
    xs[0].n = 74
    print("generic", xs[0].n, b.n)
    get_result(d, {"a": b}, b)
    print("get result", d["k"].n, b.n)
    ts = [(Box(0), 0)]
    two = Box(2)
    t = (two, 5)
    whole_tuple(ts, t)
    print("whole tuple", ts[0][0].n, two.n)
    tuple_in_list(ts, b)
    print("tuple in list", ts[0][0].n, b.n)
    td: dict[str, tuple[Box, int32]] = {}
    tuple_in_dict(td, b)
    print("tuple in dict", td["k"][0].n, b.n)
    tuple_append(ts, b)
    print("tuple append", ts[1][0].n, b.n)
    ns: list[tuple[int32, tuple[Box, int32]]] = []
    nested_append(ns, b)
    print("nested append", ns[0][1][0].n, b.n)
    print("tuple argument", tuple_argument(b), b.n)
    c = Box(3)
    ps: list[tuple[Box, Ptr[Box]]] = []
    beside_pointer(ps, b, c)
    print("beside pointer", ps[0][0].n, b.n, c.n)
    for u in tuple_yield(b):
        u[0].n = 86
        print("tuple yield", u[0].n, b.n)
    print("last use item", last_use_item(xs, b), xs[0].n)
    print("last use tuple", last_use_tuple(ts, b), ts[-1][0].n)
    print("inferred list", inferred_list(b), b.n)
    print("empty list", empty_list(b), b.n)
