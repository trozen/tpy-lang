# A borrow of a `T` element keeps `T = readonly[C]`'s const: each read-only
# binding form builds and sees the caller's element change after the call.
import asyncio
from typing import Iterator, Protocol
from tpy import int32, readonly, copy, Send


class Get(Protocol):
    def get(self) -> int32: ...


class C:
    def __init__(self, n: int32) -> None:
        self.n = n

    @readonly
    def get(self) -> int32:
        return self.n


def elem_local[T: Get](xs: list[T]) -> int32:
    best = xs[0]  # an element reference local: `unowned_t<T>&`  # tpyc: ok
    return best.get()


def rebound[T: Get](xs: list[T]) -> int32:
    best = xs[1]
    best = xs[0]  # a rebound element pointer: `unowned_t<T>*`  # tpyc: ok
    return best.get()


def joined[T: Get](xs: list[T], k: bool) -> int32:
    if k:
        best = xs[0]
    else:
        best = xs[1]
    return best.get()  # a branch-joined pointer: `unowned_t<T>*`  # tpyc: ok


def loop[T: Get](xs: list[T]) -> int32:
    s = 0
    for x in xs:  # a deduced loop variable, const as `T`'s borrow form  # tpyc: ok
        s += x.get()
    return s


def enum[T: Get](xs: list[T]) -> int32:
    s = 0
    for i, x in enumerate(xs):  # an enumerate head  # tpyc: ok
        s += (i + 1) * x.get()
    return s


def unpack[T: Get](ts: list[tuple[T, int32]]) -> int32:
    a, k = ts[0]  # a tuple-unpack target  # tpyc: ok
    return a.get() + k


def gen_loop[T: Get](xs: list[T]) -> Iterator[int32]:
    for x in xs:  # a generator frame's loop pointer  # tpyc: ok
        yield x.get()


def gen_local[T: Get](xs: list[T]) -> Iterator[int32]:
    head = xs[0]  # a generator frame's element pointer  # tpyc: ok
    yield head.get()


# Each form again, with the caller's mutable alias `m` of the element
# written AFTER the binding: the binding sees the write, so it is no copy.
def a_elem_local[T: Get](xs: list[T], m: C) -> int32:
    best = xs[0]
    m.n += 100  # tpyc: ok
    return best.get()


def a_rebound[T: Get](xs: list[T], m: C) -> int32:
    best = xs[1]
    best = xs[0]  # tpyc: ok
    m.n += 100
    return best.get()


def a_joined[T: Get](xs: list[T], k: bool, m: C) -> int32:
    if k:
        best = xs[0]
    else:
        best = xs[1]
    m.n += 100
    return best.get()  # tpyc: ok


def a_loop[T: Get](xs: list[T], m: C) -> int32:
    s = 0
    for x in xs:  # tpyc: ok
        m.n += 100
        s += x.get()
    return s


def a_enum[T: Get](xs: list[T], m: C) -> int32:
    s = 0
    for i, x in enumerate(xs):  # tpyc: ok
        m.n += 100
        s += (i + 1) * x.get()
    return s


def a_unpack[T: Get](ts: list[tuple[T, int32]],
                     us: list[tuple[C, int32]]) -> int32:
    a, k = ts[0]  # tpyc: ok
    us[0][0].n += 100
    return a.get() + k


def a_gen_loop[T: Get](xs: list[T], m: C) -> Iterator[int32]:
    for x in xs:  # tpyc: ok
        m.n += 100
        yield x.get()


def a_gen_local[T: Get](xs: list[T], m: C) -> Iterator[int32]:
    head = xs[0]  # tpyc: ok
    m.n += 100
    yield head.get()


async def a_coro_local[T: Get](xs: list[T], m: C) -> int32:
    h = xs[0]  # a coroutine frame's element pointer  # tpyc: ok
    await asyncio.sleep(0)
    m.n += 100
    return h.get()


def pick_elem[T](xs: list[T]) -> T:
    return xs[1]  # a borrow return: no fresh-result check  # tpyc: ok


def fwd_elem[T](xs: list[T]) -> T:
    return pick_elem(xs)  # a forwarded borrow call  # tpyc: ok


def dup[T](x: T) -> T:
    return copy(x)  # a fresh result: built at a value `T` only  # tpyc: ok


def dup_local[T](x: T) -> T:
    c = copy(x)
    return c  # a fresh local: the same check as `dup`  # tpyc: ok


def dup_staged[T](x: T) -> T:
    c = copy(x)
    try:
        return c  # a fresh local through a `finally`  # tpyc: ok
    finally:
        print("borrows results staged finally")


def dup_branch[T](x: T, k: bool) -> T:
    if k:
        c = copy(x)
    else:
        c = copy(x)
    return c  # a branch-hoisted fresh local (moved out)  # tpyc: ok


def dup_rebound[T](x: T) -> T:
    c = copy(x)
    c = copy(x)
    return c  # a rebound fresh local (moved out)  # tpyc: ok


def dup_send[T](x: Send[T]) -> Send[T]:
    return copy(x)  # a fresh `Send[T]` result  # tpyc: ok


def pick_local[T](xs: list[T]) -> T:
    y = xs[1]
    return y  # a borrowed element local: no fresh-result check  # tpyc: ok


def run_results(xs: list[readonly[C]], m: C) -> None:
    a = pick_elem(xs)
    b = fwd_elem(xs)
    m.n += 1000  # the results are the caller's element, not copies
    print("borrows results", a.n, b.n, dup(5), dup("s"))
    p = pick_local(xs)
    m.n += 1000
    print("borrows results local", p.n, dup_local(6), dup_local("t"))
    # Bound first: a printing argument would interleave with the line
    # (BUGS.md#print-partial-output-on-raise).
    si, ss = dup_staged(7), dup_staged("u")
    print("borrows results staged", si, ss)
    print("borrows results moved", dup_branch(8, True), dup_branch("v", False),
          dup_rebound(9), dup_rebound("w"), dup_send(10))


def run_alias(xs: list[readonly[C]], ts: list[tuple[readonly[C], int32]],
              m: C, us: list[tuple[C, int32]]) -> None:
    print("borrows alias", a_elem_local(xs, m), a_rebound(xs, m),
          a_joined(xs, True, m), a_loop(xs, m), a_enum(xs, m),
          a_unpack(ts, us), sum(a_gen_loop(xs, m)), sum(a_gen_local(xs, m)),
          asyncio.run(a_coro_local(xs, m)))


def run(xs: list[readonly[C]], ts: list[tuple[readonly[C], int32]]) -> None:
    print("borrows", elem_local(xs), rebound(xs), joined(xs, True), loop(xs),
          enum(xs), unpack(ts), sum(gen_loop(xs)), sum(gen_local(xs)))


def main() -> None:
    cs = [C(1), C(2)]
    ts = [(C(3), 4)]
    run(cs, ts)
    cs[0].n = 10
    ts[0][0].n = 30
    run(cs, ts)
    run_alias(cs, ts, cs[0], ts)
    run_results(cs, cs[1])
