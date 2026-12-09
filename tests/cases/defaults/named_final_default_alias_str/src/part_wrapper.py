# A Final / class-constant read at a recursive alias's `str` member slot
# builds a fresh wrapper from the value: each default beside its explicit
# twin, and a field chain read at a generic alias slot.
from typing import Final
from tpy import Own, int32, readonly
from consts import DEFAULT_GREETING, S


def show(x: S) -> str:
    if isinstance(x, str):
        return x
    return "list"


class G[T]:
    V: Final[str] = "gv"

    # The subject: a generic class's own constant as the default.
    def m(self, a: T, x: readonly[S] = V) -> str:
        if isinstance(x, str):
            return x
        return "list"

    def twin(self, a: T) -> str:
        return self.m(a, self.V)  # tpyc: ok


class D:
    V: Final[str] = "dv"

    # The subject: a non-generic class's constant as the default.
    def m(self, x: readonly[S] = V) -> str:
        if isinstance(x, str):
            return x
        return "list"


# The subject: an imported Final str default at a generic function.
def g[T](a: T, x: S = DEFAULT_GREETING) -> str:
    return show(x)


type Tree[T] = T | list[Tree[T]]


# `isinstance` on the generic alias renders false
# (BUGS.md#isinstance-generic-recursive-alias-false).
def leaf_count(t: Tree[int32]) -> int32:
    if isinstance(t, list):
        return len(t)
    return 1


class Inner:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


class Holder:
    inner: Inner

    def __init__(self, inner: Own[Inner]) -> None:
        self.inner = inner


def main() -> None:
    gi = G[int32]()
    print("generic class", gi.m(0), gi.twin(0))  # tpyc: ok
    d = D()
    print("plain class", d.m(), d.m(D.V), d.m(d.V))  # tpyc: ok
    print("generic fn", g(1), g("s"), g(1, DEFAULT_GREETING))  # tpyc: ok
    h = Holder(Inner(5))
    # A field chain builds its own wrapper; the source keeps its value.
    print("chain", leaf_count(h.inner.n), h.inner.n)  # tpyc: ok
