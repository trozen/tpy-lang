# A closure that may outlive its scope holds what it captures: a copy where
# something else still reaches the object. "may keep" where the variable's form
# leaves open whether it is one.
import asyncio
from typing import Callable, Iterator
from tpy import Own, copy, int32

from fixtures import P, ident


def run(f: Callable[[], int32]) -> int32:
    return f()


def bump(p: P) -> int32:
    p.v += 10
    return p.v


def by_lambda(p: P) -> None:
    f: Callable[[], int32] = lambda: bump(p)  # tpyc: warning(/copies the object 'p' refers to/)
    p.v = 5
    # CPython: 15 15
    print("lambda", f(), p.v)


def used_after() -> Callable[[], int32]:
    p = P(1)
    def add() -> int32:  # tpyc: warning(/copies local 'p' \(used after/)
        return bump(p)
    p.v = 5
    return add


# The closure owns the first object and shares the second.
def by_part(t: tuple[Own[P], P]) -> None:  # tpyc: warning(/never consumed/)
    f: Callable[[], int32] = lambda: bump(t[0]) + bump(t[1])  # tpyc: warning(/may keep its own copy of 't'/)
    f()
    # CPython: 11 12
    print("tuple", t[0].v, t[1].v)


# The warning cannot tell; both elements are shared here, as in CPython.
def hedged(t: tuple[P, P]) -> None:
    f: Callable[[], int32] = lambda: bump(t[0]) + bump(t[1])  # tpyc: warning(/may keep its own copy of 't'/)
    f()
    print("hedged", t[0].v, t[1].v)


# The inner closure copies the outer one's copy, whose warning speaks for both.
def nested(p: P) -> None:
    f: Callable[[], int32] = lambda: run(lambda: bump(p))  # tpyc: warning(/copies the object 'p' refers to/)
    f()
    # CPython: 21 21
    print("nested", f(), p.v)


# The object `add` took over is copied with it.
def closure_in_closure() -> Callable[[], int32]:
    p = P(1)
    def add() -> int32:  # tpyc: ok
        return bump(p)
    def twice() -> int32:  # tpyc: warning(/copies nested function 'add'/)
        add()
        return add()
    add()
    return twice


# `r` still points into the object the closure takes over.
def shared() -> Callable[[], int32]:
    p = P(1)
    r = ident(p)
    def add() -> int32:  # tpyc: copy_gap(escaping-closure-moves-shared-local, missing, TpyNestedDef.capture p)
        return bump(p)
    # CPython: 1
    print("shared", r.v)
    return add


# An open `T` at its last use may be a reference to the caller's object.
def open_capture[T](x: T) -> Callable[[], Own[T]]:
    def get() -> Own[T]:  # tpyc: ok
        return copy(x)
    return get


def in_comprehension(ps: list[P]) -> None:
    fs = [run(lambda: bump(p)) for p in ps]  # tpyc: warning(/copies the object 'p' refers to/) warning(/bound again on each iteration/)
    # CPython: 12 12
    print("comprehension", fs[0], ps[0].v)


# A string shows no copy; the line states its cost.
def by_cost(n: int32) -> None:
    s = "a" * n
    print("string", run(lambda: len(s)), len(s))  # tpyc: warning(/copies 's' when it is created/)


def generated(p: P) -> Iterator[int32]:
    yield run(lambda: bump(p))  # tpyc: warning(/copies the object 'p' refers to/)
    yield p.v


async def awaited(p: P) -> int32:
    await asyncio.sleep(0)
    return run(lambda: bump(p))  # tpyc: warning(/copies the object 'p' refers to/)


def main() -> None:
    by_lambda(P(1))
    f = used_after()
    # CPython: 15 25
    print("def", f(), f())
    by_part((P(1), P(2)))
    hedged((P(1), P(2)))
    nested(P(1))
    # CPython: 31
    print("closure", closure_in_closure()())
    in_comprehension([P(2)])
    by_cost(3)
    p = P(1)
    # CPython: 11 11
    print("generator", list(generated(p)))
    # CPython: 21 21
    print("async", asyncio.run(awaited(p)), p.v)
    f = shared()
    print("shared", f())
    q = P(3)
    get = open_capture(q)
    q.v = 4
    print("open", get().v)
