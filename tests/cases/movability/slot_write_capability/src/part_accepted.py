# Slot writes next to refused ones that keep compiling: a value built in
# its storage, a movable value, a lent value, a @nomove value type as a
# tuple element (a value sink). Each binding is mutated through an alias
# after.
from __future__ import annotations
from typing import Iterable, Iterator, Self
from tpy import int32, Own, nomove, Ptr, ValueType


@nomove
class P:
    def __init__(self, n: int32) -> None:
        self.n = n

    def __enter__(self) -> Self:
        return self

    def __exit__(self, et, ev, tb) -> None:
        print("exit", self.n)


class Q:
    def __init__(self, n: int32) -> None:
        self.n = n


class QMgr:
    def __init__(self, n: int32) -> None:
        self.n = n

    def __enter__(self) -> Own[Q]:
        return Q(self.n)

    def __exit__(self, et, ev, tb) -> None:
        pass


def with_root_ctor(c: bool) -> None:
    # A manager read after the `with` built by its constructor in the
    # storage declared ahead of it: no move.
    if c:
        with P(3) as w:
            w.n += 1
    else:
        with P(4) as w:
            w.n += 1
    alias = w
    alias.n += 10
    print("with_root_ctor", w.n)


def frame_with(n: int32) -> Iterator[int32]:
    # A by-value `__enter__()` result of a movable type in the frame.
    with QMgr(n) as q:
        yield q.n
        q.n += 1
        yield q.n


def frame_walrus(n: int32) -> Iterator[int32]:
    # A movable value bound by `:=` in the frame.
    if (w := Q(n)).n > 0:
        a = w
        a.n += 1
        yield w.n


def frame_union(n: int32) -> Iterator[int32]:
    # A union local whose @nomove member is never held: what moves is the Q.
    u: Q | P = Q(n)
    if isinstance(u, Q):
        yield u.n


def each_lent[T](xs: Iterable[T]) -> Iterator[int32]:
    # A generic loop over lent elements: nothing moves at a @nomove T.
    for x in xs:
        yield 1


def comp_hoist(c: bool) -> None:
    # A comprehension into storage declared ahead of the if.
    if c:
        xs = [i + 1 for i in range(3)]
    else:
        return
    ys = xs
    ys.append(9)
    print("comp_hoist", xs)


def gen(n: int32) -> Iterator[int32]:
    yield n


def gen_two_arm(c: bool) -> None:
    # A generator object bound in both arms of an if.
    if c:
        g = gen(1)
    else:
        g = gen(2)
    for v in g:
        print("gen_two_arm", v)


@nomove
class V(ValueType):
    def __init__(self, n: int32 = 0) -> None:
        self.n = n

    def __bool__(self) -> bool:
        return self.n != 0


def tuple_element() -> None:
    # A @nomove value type built into a tuple literal's element: no slot
    # write.
    t = (V(1), 2)  # tpyc: ok
    print("tuple_element", t[0].n, t[1])


def select(a: V, b: V, c: bool) -> int32:
    # A conditional between two existing values copies the one it selects.
    p = V(1)
    p = a if c else b  # tpyc: ok
    return p.n


def select_or(a: V, b: V) -> int32:
    # A value `or` between two existing values copies the one it selects.
    p = V(1)
    p = a or b  # tpyc: ok
    return p.n



def walrus_rebind(a: V) -> int32:
    # A walrus naming an existing value copies it.
    p = V(1)
    p = (w := a)  # tpyc: ok
    return p.n + w.n


class Holder:
    v: V

    def __init__(self, n: int32) -> None:
        self.v = V(n)


class Tag:
    def __init__(self, x: int32) -> None:
        self.x = x


def holder_ptr(h: Holder, tag: Tag) -> Ptr[Holder]:
    return h


def stable_select(a: Holder, b: Holder, c: bool) -> int32:
    # A conditional between fields read through pointers copies the one it
    # selects; the arms' temporaries do not own the fields.
    p = V(1)
    p = holder_ptr(a, Tag(0)).v if c else holder_ptr(b, Tag(1)).v  # tpyc: ok
    return p.n


def pass_ptr(q: Ptr[V]) -> Ptr[V]:
    return q


def deref_ptr(v: V) -> int32:
    # A checked dereference of a returned pointer copies the pointee.
    p = V(1)
    p = pass_ptr(v)  # tpyc: ok
    return p.n


def main() -> None:
    tuple_element()
    print("select", select(V(2), V(3), False), select(V(2), V(3), True))
    print("select_or", select_or(V(0), V(7)), select_or(V(2), V(7)))
    print("walrus_rebind", walrus_rebind(V(3)))
    print("stable_select", stable_select(Holder(2), Holder(3), True),
          stable_select(Holder(2), Holder(3), False))
    print("deref_ptr", deref_ptr(V(9)))
    with_root_ctor(True)
    print("frame_with", list(frame_with(5)))
    print("frame_walrus", list(frame_walrus(6)))
    print("frame_union", list(frame_union(7)))
    print("each_lent", list(each_lent([P(1), P(2)])))
    comp_hoist(True)
    gen_two_arm(False)
