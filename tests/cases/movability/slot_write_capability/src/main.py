# The slot writes a @nomove value is never refused at; each binding is mutated
# through an alias afterwards, so a silent copy would show.
from __future__ import annotations
from typing import Self
from tpy import int32, Own, nomove
import part_accepted
import part_frames_lent


@nomove
class P:
    def __init__(self, n: int32) -> None:
        self.n = n

    def __enter__(self) -> Self:
        return self

    def __exit__(self, et, ev, tb) -> None:
        print("exit", self.n)


class Node:
    def __init__(self, v: int32) -> None:
        self.v = v


def make(n: int32) -> Own[P]:
    return P(n)


def ret(n: int32) -> Own[P]:
    return P(n)


def take(p: P) -> int32:
    p.n += 1
    return p.n


def pick[T](c: bool, a: T, b: T) -> T:
    # A lent value of an open T re-points the local: no move.
    z = a
    if not c:
        z = b
    return z


def choose[T](c: bool, a: T, b: T) -> T:
    if c:
        return a
    return b


class Wrap[T]:
    def __init__(self, x: Own[T]) -> None:
        self.x = x


# The warnings are false: each arm forwards its parameter
# (BUGS.md#own-param-forwarded-in-arm-uncredited).
def choose_owned[T](a: Own[T], b: Own[T], c: bool) -> Own[Wrap[T]]:  # tpyc: warning(/param 'a' is never consumed/) warning(/param 'b' is never consumed/)
    # An owned open value lands in storage declared ahead of the if:
    # accepted at a movable T.
    if c:
        z = Wrap[T](a)
    else:
        z = Wrap[T](b)
    return z


G = P(40)


def direct() -> None:
    # Built at the declaration: no move.
    p = P(1)
    q = p
    q.n += 1
    print("direct", p.n)


def owned_call() -> None:
    # An owned call result of the declared type is built in place.
    p = make(3)
    q = p
    q.n += 1
    print("owned_call", p.n)


def ternary(c: bool) -> None:
    # The conditional expression builds in place.
    z = P(1) if c else P(2)
    a = z
    a.n += 10
    print("ternary", z.n)


def returned() -> None:
    # A returned prvalue.
    p = ret(7)
    print("returned", take(p), p.n)


def argument() -> None:
    # A prvalue argument.
    print("argument", take(P(4)))


def module_global() -> None:
    # A module-level first value.
    G.n += 1
    print("module_global", G.n)


def with_manager() -> None:
    # A `with` manager built at its declaration.
    with P(5) as v:
        v.n += 1


def union_movable() -> None:
    # A union local of a movable member beside a @nomove one.
    u: Node | P = Node(1)
    u = Node(2)
    if isinstance(u, Node):
        print("union_movable", u.v)


def generic_lent(c: bool) -> None:
    # A generic body reseating a lent T at a @nomove P.
    a = P(9)
    b = P(2)
    r = pick(c, a, b)
    r.n += 100
    print("generic_lent", a.n, b.n)


def generic_movable() -> None:
    # A generic body at a movable type.
    x = Node(1)
    y = Node(2)
    print("generic_movable", choose(False, x, y).v)


def generic_owned() -> None:
    # The owned twin at a movable type; the result aliases the moved Node.
    w = choose_owned(Node(3), Node(4), True)
    alias = w.x
    alias.v += 10
    print("generic_owned", w.x.v)


def main() -> None:
    direct()
    owned_call()
    ternary(True)
    returned()
    argument()
    module_global()
    with_manager()
    union_movable()
    generic_lent(True)
    generic_movable()
    generic_owned()
    part_accepted.main()
    part_frames_lent.main()


main()
