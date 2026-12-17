# A local first bound to a record element of a tuple and then rebound
# (`a = t[0]; a = q`) re-points as the scalar `a = b; a = q` does.
from typing import Iterator

from tpy import Own, int32, readonly

from fixtures import Box, H
import part_del


# free fn: borrow-tuple local
def tuple_local(b: Box, q: Box) -> None:
    t = (b, 1)
    a = t[0]  # tpyc: ok
    a.n = 3
    a = q  # tpyc: ok
    a.n = 4
    print("tuple_local", b.n, q.n, t[0].n)


# free fn: borrow-tuple parameter
def param_rebind(p: tuple[Box, int32], q: Box) -> None:
    a = p[0]  # tpyc: ok
    a.n = 5
    a = q  # tpyc: ok
    a.n = 6
    print("param", p[0].n, q.n)


# free fn: an element the tuple holds inline
def inline_elem(q: Box) -> None:
    w = (Box(2), 1)
    a = w[0]  # tpyc: ok
    a.n = 7
    a = q
    a.n = 8
    print("inline", w[0].n, q.n)


# free fn: an `Own` tuple parameter's element
def own_param(p: Own[tuple[Box, int32]], q: Box) -> None:
    a = p[0]  # tpyc: ok
    a.n = 9
    a = q
    a.n = 10
    print("own_param", p[0].n, q.n)


# free fn: the reseat takes another tuple's element
def elem_reseat(p: tuple[Box, int32], r: tuple[Box, int32]) -> None:
    a = p[0]
    a.n = 13
    a = r[0]  # tpyc: ok
    a.n = 14
    print("elem_reseat", p[0].n, r[0].n)


# free fn: readonly tuples, the slot a const pointer
def readonly_reseat(p: readonly[tuple[Box, int32]],
                    r: readonly[tuple[Box, int32]]) -> None:
    a = p[0]
    n0 = a.n
    a = r[0]  # tpyc: ok
    print("readonly", n0, a.n)


# closure: reads the name after the rebind (late binding)
def closure(b: Box, q: Box) -> None:
    t = (b, 1)
    a = t[0]
    a.n = 15

    def show() -> int32:
        return a.n
    a = q
    a.n = 16
    print("closure", b.n, q.n, show())


# match arm
def match_arm(k: int32, b: Box, q: Box) -> None:
    t = (b, 1)
    match k:
        case 1:
            a = t[0]  # tpyc: ok
            a.n = 17
            a = q
            a.n = 18
        case _:
            pass
    print("match", b.n, q.n)


# loop body (the name is not read after the loop:
# BUGS.md#loop-body-first-binding-read-after-loop-dangles)
def loop_body(p: tuple[Box, int32], q: Box) -> None:
    for i in range(2):
        a = p[0]  # tpyc: ok
        a.n += 1
        a = q
        a.n += 10
    print("loop", p[0].n, q.n)


# generator: the reseat source a local of the generator
def gen(p: tuple[Box, int32]) -> Iterator[int32]:
    a = p[0]
    a.n = 19
    yield a.n
    c = Box(30)
    a = c
    a.n += 1
    yield a.n


# try/finally body
def try_finally(p: tuple[Box, int32], q: Box) -> None:
    try:
        a = p[0]
        a.n = 20
        a = q
        a.n = 21
    finally:
        print("try_finally", p[0].n, q.n)


# an Optional local re-pointed at a container element, mutable and readonly
def opt_reseat(items: list[Box], ro: readonly[list[Box]]) -> None:
    saved: Box | None = None
    saved = items[0]  # tpyc: ok
    if saved is not None:
        saved.n = 40
    r: readonly[Box] | None = None
    r = ro[0]  # tpyc: ok
    print("opt_reseat", items[0].n, r.n if r is not None else -1)


# inverse: a single binding of the element
def single(b: Box) -> None:
    t = (b, 1)
    a = t[0]  # tpyc: ok
    a.n = 22
    print("single", b.n)


# inverse: the scalar twin
def scalar_twin(b: Box, q: Box) -> None:
    a = b
    a.n = 23
    a = q  # tpyc: ok
    a.n = 24
    print("scalar_twin", b.n, q.n)


def main() -> None:
    h = H()
    # a named argument: BUGS.md#method-temp-arg-reseat-param-rejects
    q0 = Box(0)
    h.rebind(q0)
    tuple_local(Box(0), Box(0))
    b = Box(0)
    param_rebind((b, 1), Box(0))
    inline_elem(Box(0))
    own_param((Box(0), 1), Box(0))
    r = Box(0)
    elem_reseat((b, 1), (r, 2))
    readonly_reseat((b, 1), (r, 2))
    closure(Box(0), Box(0))
    match_arm(1, Box(0), Box(0))
    loop_body((b, 1), Box(0))
    print("gen", list(gen((b, 1))), b.n)
    try_finally((b, 1), Box(0))
    part_del.main(b)
    xs = [Box(1)]
    opt_reseat(xs, xs)
    single(Box(0))
    scalar_twin(Box(0), Box(0))


main()
