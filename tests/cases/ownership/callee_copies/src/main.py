# Copies a callee makes of its argument, counted by `__copy__`; `callee_copies`
# of tests/copy_verdict.py must answer the same. CPython runs the hook for the
# written `copy(p)` alone.
from typing import Any, Callable, TypedDict, cast
from tpy import Own, copy, int32


class P:
    v: int32

    def __init__(self, v: int32) -> None:
        self.v = v

    def __copy__(self) -> Own["P"]:
        print("  copy", self.v)
        return P(self.v)


class Oops(Exception):
    def __init__(self, n: int32) -> None:
        super().__init__("oops")
        self.n = n

    def __copy__(self) -> Own["Oops"]:
        print("  copy oops")
        return Oops(self.n)


class Adder:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n

    def __call__(self, x: int32) -> int32:
        self.n += x
        return self.n

    def __copy__(self) -> Own["Adder"]:
        print("  copy adder")
        return Adder(self.n)


class Row(TypedDict):
    p: P


def first(xs: Own[list[P]]) -> int32:  # tpyc: warning(/never consumed/)
    keep = xs
    return keep[0].v


def main() -> None:
    p = P(1)
    ps: list[P] = []
    ps.append(P(2))
    ps.append(P(3))

    print("lent list at list()")  # one per element
    a = list(ps)  # tpyc: warning(/copies P elements/)
    print("lent list at extend()")  # one per element
    a.extend(ps)  # tpyc: warning(/copies P elements/)
    print("dict update from a display")  # into the pair, then into the dict
    d: dict[int32, P] = {}
    d.update({4: P(4)})
    print("dict display")  # the same
    e = {1: p}  # tpyc: warning(/copies P into owned storage/)
    # The copy written, then one of each element out of the C++ initializer
    # list, which shows as part of the literal
    # (BUGS.md#list-literal-record-copy-hook-runs,
    # BUGS.md#list-literal-owned-elem-initializer-copy).
    print("copy() in a list display")
    c1: list[P] = [copy(p), P(8)]
    print("repeat of a name")  # into the prototype, then one per slot
    r = [p] * 3  # tpyc: warning(/each place gets its own copy of P; create a separate value for each/)
    print("repeat of a new value")  # one per slot
    s = [P(7)] * 2  # tpyc: warning(/each place gets its own copy of P; create a separate value for each/)
    print("TypedDict constructor")
    row = Row(p=p)  # tpyc: warning(/copies P into owned storage/)
    print("Callable")
    add = Adder(1)
    f: Callable[[int32], int32] = add  # tpyc: warning(/copies Adder into owned storage/)
    print(f(5), add.n)
    print("into Any")
    cell: Any = p  # tpyc: warning(/copies P into Any/)
    print("cast out of Any")
    q = cast(P, cell)  # tpyc: warning(/copies P into owned storage/)
    q.v = 50
    print("raise")
    err = Oops(1)
    try:
        raise err  # tpyc: warning(/copies Oops into owned storage/)
    except Oops as c:
        c.n = 9
    print(err.n)
    print("moved list")  # no element copied
    print(first(ps))

    print(p.v, len(a), len(d), len(e), len(r), len(s), row["p"].v, len(c1))


main()
