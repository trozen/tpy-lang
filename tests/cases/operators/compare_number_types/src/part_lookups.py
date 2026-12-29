# `in` compares the needle with the elements by the rule of main.py; a constant
# looked up in a set or a dict becomes a key, as one stored there does.
from tpy import Array, Span, float32, int32, int64, readonly, uint32


# A class extending a set looks its keys up as the set does, whatever it
# names its type parameter.
class Ids[E](set[E]):
    pass


class Halves(set[float32]):
    pass


def literals(n: int64, u: uint32, x: float) -> None:
    print("tuple literal", n in (1, u), u in (1, n), n not in (u, 7), 2 in (u, x))  # tpyc: ok
    print("list literal", u in [1, 2], u in [4294967295, 1], n in [u, 3], 7 in [n, 2])  # tpyc: ok
    print("set literal", u in {1, 2}, n in {1, 2}, 7 not in {u, 2})  # tpyc: ok
    print("tuples in a list literal", (u, 1) in [(1, 1), (2, 1)], (n, x) in [(7, 0.5)])  # tpyc: ok


def sequences(n: int64, i: int32, x: float, us: list[uint32], arr: Array[int32, 2],
              sp: Span[uint32], ys: list[float32]) -> None:
    print("list", n in us, -1 in arr, i in [n], 7 in us)  # tpyc: ok
    print("Array", n in arr, x in arr)  # tpyc: ok
    print("Span", n in sp, 7 in sp)  # tpyc: ok
    print("range", n in range(-3, 8), x in range(3))  # tpyc: ok
    print("float32 list", 0.5 in ys, x in ys, 0.1 in ys, 1.0 in ys)  # tpyc: ok


def float32_values(v: dict[str, float32]) -> None:
    print("float32 values", 0.5 in v.values(), 0.1 in v.values(), 1.0 in v.values())  # tpyc: ok


def pair(found: bool) -> tuple[int32, int32] | None:
    if found:
        return (0, -1)
    return None


# A tuple among elements that may be None compares as beside plain ones.
def optional_tuples(t: tuple[int32, int64], ts: list[tuple[int32, int32] | None]) -> None:
    print("optional tuples", t in ts, (0, -1) in ts, (0, 1) in ts)  # tpyc: ok


# A bool in a tuple literal beside an `int`. An element of a list[bool] that
# may be written is refused there (error_compare_number_types).
def bools(b: bool, z: int, i: int32, bs: list[bool], fixed: readonly[list[bool]],
          arr: Array[bool, 2]) -> None:
    print("bool", b in (z, z), z in (b, 7), arr[0] in (z, z), fixed[0] in (z, z), bool(bs[0]) in (z, z))  # tpyc: ok
    print("list[bool]", bs[0] in (i, i), i in (bs[0], b), bs[0] in (b, True))  # tpyc: ok
    print("list[bool] or bool", (bs[0] if i > 0 else b) in (z, z))  # tpyc: ok


# An element that can only be read compares with an `int` as a bool does, a
# subscript known to be in range included.
def readonly_bools(z: int, fixed: readonly[list[bool]]) -> None:
    print("readonly list[bool]", fixed[0] == z, z != fixed[0], fixed[0] in (z, z))  # tpyc: ok
    print("ordered", fixed[0] < z, fixed[0] <= z, fixed[0] > z, fixed[0] >= z)  # tpyc: ok
    print("int first", z < fixed[0], z <= fixed[0], z > fixed[0], z >= fixed[0])  # tpyc: ok
    for x in fixed:
        print("each", x == z, x < z)  # tpyc: ok
    for k in range(len(fixed)):
        print("in range", fixed[k] == z, z >= fixed[k], fixed[k] in (z, z))  # tpyc: ok


# A set written in the lookup and one with a name answer the same.
def sets(n: int64, i: int32, u: uint32, s: set[uint32], fs: set[float32]) -> None:
    named = {u, 7}
    print("set", n in s, n in named, n in {u, 7}, 7 in s, 7 in {u, 7})  # tpyc: ok
    print("float32 set", 0.5 in fs, 1.0 in fs, 0.5 in {float32(0.5)}, 3.0 in {float32(0.5)})  # tpyc: ok


def subclasses(n: int64, ids: Ids[uint32], halves: Halves) -> None:
    print("set subclass", n in ids, 7 in ids, 0.5 in halves, 1.0 in halves)  # tpyc: ok


def dicts(n: int64, d: dict[uint32, int32], v: dict[int32, uint32],
          o: dict[int32, uint32 | None]) -> None:
    print("dict", n in d, 7 in d)  # tpyc: ok
    print("keys", n in d.keys(), 7 in d.keys())  # tpyc: ok
    print("values", n in v.values(), 7 in v.values())  # tpyc: ok
    print("optional values", n in o.values(), 7 in o.values())  # tpyc: ok


def main() -> None:
    literals(-1, 4294967295, 2.0)
    literals(7, 7, 0.5)
    top: list[uint32] = [4294967295]
    sevens: list[uint32] = [7]
    sequences(-1, -1, 0.5, top, [-1, 2], top, [0.5])
    sequences(7, 7, 2.0, sevens, [7, 2], sevens, [1.0])
    sets(-1, 7, 4294967295, {4294967295}, {0.5})
    sets(7, 7, 7, {7}, {1.0})
    ids = Ids[uint32]()
    ids.add(4294967295)
    halves = Halves()
    halves.add(0.5)
    subclasses(-1, ids, halves)
    subclasses(4294967295, ids, halves)
    float32_values({"a": 0.5, "b": 1.0})
    optional_tuples((0, 4294967295), [pair(False), pair(True)])
    optional_tuples((0, -1), [pair(False), pair(True)])
    bools(True, 1, 1, [True], [True], [True, False])
    bools(False, 1, 0, [True], [True], [True, False])
    readonly_bools(1, [True, False])
    readonly_bools(0, [True, False])
    dicts(-1, {4294967295: 1}, {1: 4294967295}, {1: 4294967295})
    dicts(7, {7: 1}, {1: 7}, {1: None, 2: 7})
