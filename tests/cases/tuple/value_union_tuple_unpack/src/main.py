# A tuple with a value-union element unpacks into names, as one with scalar
# elements does: off a local, a list element, a call result.
from tpy import int32, int64
import part_callable
import part_positions


# free function: a fresh unpack of a local tuple
def fresh_local() -> None:
    t: tuple[int32 | int64, int32] = (int64(5), 1)
    x, n = t  # tpyc: ok
    print("fresh_local", isinstance(x, int64), n)


# an unpack assigning names already bound
def assign_in_place() -> None:
    t: tuple[int32 | int64, int32] = (int64(5), 1)
    u: tuple[int32 | int64, int32] = (int32(6), 2)
    x, n = t
    x, n = u  # tpyc: ok
    print("assign_in_place", isinstance(x, int64), n)


# a list element as the source; the list changes after the unpack
def from_subscript(ts: list[tuple[int32 | int64, int32]]) -> None:
    x, k = ts[0]  # tpyc: ok
    ts.clear()
    print("from_subscript", isinstance(x, int64), k, len(ts))


def mk() -> tuple[int32 | int64, int32]:
    return (int64(9), 3)


# a call result
def from_call() -> None:
    x, n = mk()  # tpyc: ok
    print("from_call", isinstance(x, int64), n)


# a str member, rebound from the next element
def str_union(ts: list[tuple[int32 | str, int32]]) -> None:
    s, _ = ts[0]
    s, _ = ts[1]  # tpyc: ok
    print("str_union", isinstance(s, str), s)


# a loop head over the same list
def head_outer(ts: list[tuple[int32 | int64, int32]]) -> None:
    x: int32 | int64 = 0
    for x, _ in ts:
        pass
    print("head_outer", isinstance(x, int64))


# a non-union element of such a tuple reads by subscript; the union element
# `t[0]` stays refused (BUGS.md#value-union-tuple-element-reads-reject)
def sibling_read() -> None:
    t: tuple[int64 | str, int32] = (int64(5), 11)
    y = t[1]  # tpyc: ok
    print("sibling_read", y)


def main() -> None:
    fresh_local()
    sibling_read()
    assign_in_place()
    from_subscript([(int64(5), 1), (int32(2), 2)])
    from_call()
    str_union([(int32(1), 1), ("a long string past any small buffer", 2)])
    head_outer([(int64(5), 1), (int32(2), 2)])
    part_positions.main()
    part_callable.main()


main()

# module-level statement: an unpack into globals
TS: list[tuple[int32 | int64, int32]] = [(int64(5), 1)]
gx, gn = TS[0]  # tpyc: ok
print("module", isinstance(gx, int64), gn)
