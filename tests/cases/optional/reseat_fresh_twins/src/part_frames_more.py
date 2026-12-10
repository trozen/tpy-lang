# More generator twins: the shapes review found unpinned. Each write after a
# suspension lands in the frame's own storage, or keeps the head rule its
# plain twin has.
from typing import Iterator
from tpy import int32, readonly
import json
from fixtures import A, Dog, hear, make_opt, show
from frame_fixtures import Calls, make_holder, mk_sub, total
from frame_subclasses import Base, make_gen_sub, make_sub


def g_concat(a: list[int32]) -> Iterator[int32]:
    # straight line: a list concatenation into an Optional list local
    xs: list[int32] | None = [1]
    ys = xs
    yield 0
    xs = a + [2]  # tpyc: ok
    if xs is not None:
        xs.append(5)
    print("gen concat", -1 if xs is None else len(xs),
          -1 if ys is None else len(ys), len(a))


def g_for_walrus() -> Iterator[int32]:
    # loop: a walrus in the body, its name read after the loop
    for i in range(2):
        yield i
        if (w := make_opt(i + 7)) is not None:  # tpyc: ok
            w.n += 1
    print("gen for walrus", show(w))


def g_sub() -> Iterator[int32]:
    # a subclass object a call returns, into the base's Optional local
    x: A | None = A(1)
    y = x
    yield 0
    x = mk_sub(3)  # tpyc: warning(/upcast narrows/)
    if x is not None:
        x.n += 10
    print("gen sub", show(x), show(y))


def g_const(h: readonly[A]) -> Iterator[int32]:
    # a readonly parameter's alias, then a fresh object into the const field
    x: A | None = h
    yield 0
    x = A(5)  # tpyc: ok
    # read in place: passing x to a mutable parameter fails the C++ build
    # (BUGS.md#frame-const-field-fresh-rebind-mutable-arg-gpp)
    print("gen const", x.n if x is not None else -1, h.n)


def g_poly() -> Iterator[int32]:
    # a subclass of another module, and a generic one, held whole by the field
    x: Base | None = None
    yield 0
    x = make_sub(5)  # tpyc: warning(/upcast narrows/)
    if x is not None:
        x.n += 1
        print("gen poly module", x.speak())
    x = make_gen_sub(2)
    if x is not None:
        print("gen poly generic", x.speak())


def g_union() -> Iterator[int32]:
    # a rebound union local: its field holds the union whole
    v = json.loads("[1]")
    w = v
    yield 0
    v = json.loads("[5, 6]")  # tpyc: ok
    if isinstance(v, list):
        v.append(7)
    print("gen union", json.dumps(v), json.dumps(w))


def g_nested_branch_types(c1: bool, c2: bool) -> Iterator[int32]:
    # nested arms under the first: the write after the join decides on the
    # type the frame registered, not an inner arm's narrower one
    if c1:
        if c2:
            p = A(1)
            yield 0
        else:
            p = A(2)
            yield 1
    else:
        p: A | None = None
        yield 2
    p = make_holder(5).o  # tpyc: ok
    if p is not None:
        p.n += 1
    print("gen nested branch types", show(p))


def g_nested_branch_walrus(c1: bool, c2: bool) -> Iterator[int32]:
    # a walrus after the nested arms writes the frame field the arms bound
    if c1:
        if c2:
            p = A(1)
            yield 0
        else:
            p = A(2)
            yield 1
    else:
        p: A | None = None
        yield 2
    if (p := make_holder(5).o) is not None:  # tpyc: ok
        p.n += 1
    print("gen nested branch walrus", show(p))


def g_join(c: bool) -> Iterator[int32]:
    # a walrus binding in one arm, reassigned and tested after the join
    if c:
        yield 1
        k = (p := A(5)).n  # tpyc: ok
    else:
        p: A | None = None
        k = 0
        yield 0
    p = make_opt(7)
    if p is not None:
        p.n += k
    print("gen join", show(p))


def g_while_hear(calls: Calls) -> Iterator[int32]:
    # suspending while head: a temporary argument evaluated once per pass
    x: A | None = A(1)
    k = 3
    while (x := make_opt(hear(Dog(k - calls.tick())))) is not None:  # tpyc: ok
        yield x.n
        k -= 1
    print("gen while hear", show(x), k, calls.n)


def g_if_varargs() -> Iterator[int32]:
    # suspending if head: a varargs walrus, a yield in its body
    x: A | None = A(1)
    y = x
    yield 0
    if (x := A(total(3, 4))) is not None:  # tpyc: ok
        yield x.n
        x.n += 1
    print("gen if varargs", show(x), show(y))


def g_scalar_while() -> Iterator[int32]:
    # while head: a scalar walrus over a varargs call
    n = 3
    while (n := total(n, -1)) > 0:  # tpyc: ok
        yield n
    print("gen scalar while", n)


def g_first_while() -> Iterator[int32]:
    # while head: a rebound pointer local's first binding over a varargs call
    k = 2
    seen = 0
    while (p := A(total(k, 1))).n > 1:  # tpyc: ok
        yield p.n
        p.n += 10
        seen += p.n
        p = A(1)
        k -= 1
    print("gen first while", p.n, seen)


def g_rebind_while() -> Iterator[int32]:
    # while head: the same local reassigned by the walrus over a varargs call
    k = 2
    seen = 0
    p = A(0)
    yield 0
    while (p := A(total(k, 1))).n > 1:  # tpyc: ok
        yield p.n
        p.n += 10
        seen += p.n
        k -= 1
    print("gen rebind while", p.n, seen)


def drain(g: Iterator[int32]) -> None:
    for _ in g:
        pass


def main() -> None:
    drain(g_concat([1]))
    drain(g_for_walrus())
    drain(g_sub())
    drain(g_const(A(2)))
    drain(g_poly())
    drain(g_union())
    drain(g_nested_branch_types(True, True))
    drain(g_nested_branch_types(False, True))
    drain(g_nested_branch_walrus(True, True))
    drain(g_nested_branch_walrus(False, True))
    drain(g_join(True))
    drain(g_join(False))
    drain(g_while_hear(Calls()))
    drain(g_if_varargs())
    drain(g_scalar_while())
    drain(g_first_while())
    drain(g_rebind_while())
