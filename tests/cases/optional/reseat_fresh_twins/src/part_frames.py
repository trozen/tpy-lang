# Generator twins of the fresh reassignments: each write after a suspension
# lands in the frame's own storage and re-points at the object CPython binds.
from typing import Iterator
from tpy import int32, copy
from fixtures import A, Dog, P, hear, make_opt, show
from frame_fixtures import Calls, total


def g_select(c: bool) -> Iterator[int32]:
    # loop: a fresh select after a yield, a new object each pass
    x: A | None = A(1)
    y = x
    for i in range(2):
        yield i
        x = A(5 + i) if c else A(0)  # tpyc: ok
        if x is not None:
            x.n += 10
    print("gen select", show(x), show(y))


def g_comp() -> Iterator[int32]:
    # straight line: a comprehension into an Optional list local
    xs: list[int32] | None = [1]
    ys = xs
    yield 0
    xs = [i * 2 for i in range(3)]  # tpyc: ok
    if xs is not None:
        xs.append(9)
    print("gen comp", -1 if xs is None else len(xs), -1 if ys is None else len(ys))


def g_temps(c: bool) -> Iterator[int32]:
    # branch: a constructor and an Own[T | None] call whose argument needs a temporary
    x: A | None = A(1)
    v = make_opt(2)
    w = v
    yield 0
    if c:
        x = A(hear(Dog(7)))  # tpyc: ok
        v = make_opt(hear(Dog(8)))  # tpyc: ok
    if v is not None:
        v.n += 100
    print("gen temps", show(x), show(v), show(w))


def g_copy(p: P) -> Iterator[int32]:
    # try-finally: copy() into an Optional local, a new object
    x: P | None = P(1)
    try:
        yield 0
        x = copy(p)  # tpyc: ok
        if x is not None:
            x.n += 10
    finally:
        print("gen copy", -1 if x is None else x.n, p.n)


def g_list_temps() -> Iterator[int32]:
    # rebound list local: a literal whose element needs a temporary
    xs = [1]
    ys = xs
    yield 0
    xs = [hear(Dog(7)), 2]  # tpyc: ok
    xs.append(3)
    print("gen list temps", len(xs), len(ys))


def g_walrus_hoisted() -> Iterator[int32]:
    # walrus head into a binding the try hoists
    try:
        yield 0
        if (p := make_opt(6)) is not None:  # tpyc: ok
            p.n += 1
    finally:
        print("gen hoisted finally")
    print("gen hoisted", show(p))


def g_walrus_select(c: bool) -> Iterator[int32]:
    # walrus head from a select
    x: A | None = A(1)
    y = x
    yield 0
    if (x := (A(2) if c else A(3))) is not None:  # tpyc: ok
        x.n += 10
    print("gen walrus select", show(x), show(y))


def g_walrus_comp() -> Iterator[int32]:
    # walrus head from a comprehension
    xs: list[int32] | None = [1]
    ys = xs
    yield 0
    if (xs := [i for i in range(4)]) is not None:  # tpyc: ok
        xs.append(7)
    print("gen walrus comp", -1 if xs is None else len(xs), -1 if ys is None else len(ys))


def g_walrus_varargs() -> Iterator[int32]:
    # if head: a walrus whose value takes a statement temporary (the varargs tuple)
    x: A | None = A(1)
    y = x
    yield 0
    if (x := A(total(3, 4))) is not None:  # tpyc: ok
        x.n += 1
    print("gen walrus varargs", show(x), show(y))


def g_while_head(calls: Calls) -> Iterator[int32]:
    # suspending while head: the walrus's argument is evaluated once per pass
    x: A | None = A(1)
    k = 3
    while (x := make_opt(k - calls.tick())) is not None:  # tpyc: ok
        yield x.n
        k -= 1
    print("gen while head", show(x), k, calls.n)


def drain(g: Iterator[int32]) -> None:
    for _ in g:
        pass


def main() -> None:
    drain(g_select(True))
    drain(g_select(False))
    drain(g_comp())
    drain(g_temps(True))
    drain(g_copy(P(4)))
    drain(g_list_temps())
    drain(g_walrus_hoisted())
    drain(g_walrus_select(True))
    drain(g_walrus_comp())
    drain(g_walrus_varargs())
    drain(g_while_head(Calls()))
