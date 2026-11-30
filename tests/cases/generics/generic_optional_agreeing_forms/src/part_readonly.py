# `readonly[C]` and `T = None` shapes that read only: a class spelled at a
# concrete `readonly[C]` site holds the owned form (a copy, as its twin), a borrowed
# `readonly[C]` only read, an Rc clone at `readonly[C]` (a `Ptr[T]` field),
# a callable never called at `T = None`, and an empty container at
# `readonly[C]`. The copies here are the twin's, so the sections only read.
from typing import Callable, Iterator
from tpy import Own, copy, int32, readonly
from tplib.rc import Rc


class C:
    def __init__(self, n: int32) -> None:
        self.n = n


class Keep[T]:
    def __init__(self, v: T) -> None:
        self.v = v  # tpyc: warning(/may copy T into field/)

    def get(self) -> T:
        return self.v


class Empty[T]:
    items: list[T]

    def __init__(self) -> None:
        self.items = []


def gen[T](o: T) -> Iterator[T]:
    # a bare `T` parameter borrows the caller's object, as the twin's does
    yield o


def ignore[T](x: T, f: Callable[[], T | None]) -> int32:
    return 7


def outer[T](x: T) -> int32:
    return ignore(x, lambda: x)  # tpyc: warning(/lambda at line \d+ may keep/) warning(/may copy T into owned storage/)


def ro(c: readonly[C], r: readonly[Rc[C]]) -> None:
    k = Keep[readonly[C]](c)  # the concrete site: `Keep<C>`  # tpyc: ok
    print("ro concrete", k.v.n, k.get().n)
    e = Empty[readonly[C]]()  # tpyc: ok
    print("ro empty", len(e.items))
    for x in gen(c):  # tpyc: ok
        print("ro gen", x.n)
    r2 = r.clone()  # tpyc: ok
    print("ro rc", r2.get().n)


def is_none_ro[V](x: readonly[V] | None) -> bool:
    return x is None


def mk_ro[V](x: V) -> Own[readonly[V] | None]:
    return copy(x)


# A hoisted walrus bound to an `Own[readonly[V] | None]` call result: its
# consumer is instantiated at `V`, the result's payload.
def ro_walrus[V](x: V, c: bool) -> bool:
    if c:
        r = is_none_ro(m := mk_ro(x))  # tpyc: ok
    else:
        m = None
        r = True
    return r and (m is None)


def main() -> None:
    ro(C(4), Rc.new(C(5)))
    print("none unused", outer(None))  # the callback is never called  # tpyc: ok
    print("ro walrus", ro_walrus(C(1), True), ro_walrus(C(1), False),
          ro_walrus(1, True), ro_walrus(1, False))
