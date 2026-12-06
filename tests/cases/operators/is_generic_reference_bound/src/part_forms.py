# `is` on type-parameter operands of further forms: readonly, a class bound
# (with multiple inheritance, and a subclass bound against its base), a
# `U: T` chain, `ComparableRef`, a class-bounded caller
# of a `ReferenceType` callee, an open `T` result (a call or a `@property`)
# bound to a name first (also before reading a member off it), two None
# `T | None` operands, and `x is None` decided by a class bound (also through
# a `U: T` chain).
from __future__ import annotations

from typing import Protocol

from tpy import ComparableRef, Own, Ptr, ReferenceType, int32, readonly


class Node:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


class Other:
    tag: int32

    def __init__(self) -> None:
        self.tag = 0


class Sub(Other, Node):
    def __init__(self, n: int32) -> None:
        Other.__init__(self)
        Node.__init__(self, n)


class Rank:
    v: int32

    def __init__(self, v: int32) -> None:
        self.v = v

    def __lt__(self, other: Rank) -> bool:
        return self.v < other.v


# readonly operands
def same_ro[T: ReferenceType](a: readonly[T], b: readonly[T]) -> bool:
    return a is b  # tpyc: ok


# class bound: a `T` against its bound and against a base of it
def is_node[T: Node](a: T, b: Node) -> bool:
    return a is b  # tpyc: ok


# subclass bound against a base of it: related through the bound's bases
def sub_is_node[T: Sub](a: T, b: Node) -> bool:
    return a is b  # tpyc: ok


# two `T | None` operands: two Nones are one None
def same_opt[T: ReferenceType](a: T | None, b: T | None) -> bool:
    return a is b  # tpyc: ok


# a `str` bound excludes None, so the test is decided, as for `x: str`
def str_is_none[T: str](x: T) -> bool:
    if x is None:  # tpyc: ok
        return True
    return False


# a class bound excludes None the same way
def node_is_none[T: Node](x: T) -> bool:
    if x is None:  # tpyc: ok
        return True
    return False


# `U: T` chain: a class bound reached through the chain excludes None too
def chain_is_none[T: Node, U: T](x: U) -> bool:
    if x is None:  # tpyc: ok
        return True
    return False


# `U: T` chain: the two parameters are related through the bound
def chained[T: ReferenceType, U: T](a: T, b: U) -> bool:
    return a is b  # tpyc: ok


# a sub-protocol of ReferenceType
def same_cmp[T: ComparableRef](a: T, b: T) -> bool:
    return a is b  # tpyc: ok


def holds[U: ReferenceType](xs: list[U], d: U) -> bool:
    for x in xs:
        if x is d:
            return True
    return False


# a class-bounded `A` passes to a `ReferenceType` callee
def holds_node[A: Node](xs: list[A], d: A) -> bool:
    return holds(xs, d)  # tpyc: ok


class Bag[T]:
    items: list[T]

    def __init__(self) -> None:
        self.items = []

    def put(self, v: Own[T]) -> None:
        self.items.append(v)

    def first(self) -> T:
        return self.items[0]


# an open `T` result bound to a name, then compared
def first_is[T: ReferenceType](b: Bag[T], v: T) -> bool:
    r = b.first()
    return r is v  # tpyc: ok


class Shelf[T: ReferenceType]:
    items: list[T]

    def __init__(self) -> None:
        self.items = []

    def first(self) -> T:
        return self.items[0]

    # method: the class's open `T` result bound to a name, then compared
    def first_is(self, v: T) -> bool:
        r = self.first()
        return r is v  # tpyc: ok

    @property
    def front(self) -> T:
        return self.items[0]

    # method: a `@property`'s open `T` result bound to a name, then compared
    def front_is(self, v: T) -> bool:
        r = self.front
        return r is v  # tpyc: ok


class HasNode(Protocol):
    child: Node


class Holder:
    child: Node

    def __init__(self, child: Own[Node]) -> None:
        self.child = child


class Crate[T: HasNode]:
    items: list[T]

    def __init__(self) -> None:
        self.items = []

    def first(self) -> T:
        return self.items[0]

    # method: the open `T` result bound to a name, then a member read off it
    def has(self, c: Node) -> bool:
        r = self.first()
        return r.child is c  # tpyc: ok


def head[T](xs: list[T]) -> T:
    return xs[0]


# a generic call's result in a concrete caller: a borrow of the element
def head_is(xs: list[Node], v: Node) -> bool:
    return head(xs) is v  # tpyc: ok


def same[T: ReferenceType](a: T, b: T) -> bool:
    return a is b  # tpyc: ok


# `list[T]` operands are containers whatever `T` is: the plain identity render
def same_list[T](xs: list[T], ys: list[T]) -> bool:
    return xs is ys  # tpyc: ok


# a user function the runtime's identity helper must not pick up by name
def same_object(a: Ptr[readonly[Node]], b: Ptr[readonly[Node]]) -> bool:
    return False


def main() -> None:
    xs = [Node(1), Node(1)]
    n = xs[0]
    m = xs[1]
    print("forms readonly:", same_ro(n, n), same_ro(n, m))
    s = Sub(2)
    print("forms class bound:", is_node(s, s), is_node(n, s), is_node(n, n))
    print("forms chain:", chained(n, s), chained(s, s))
    r = Rank(1)
    print("forms cmp:", same_cmp(r, r), same_cmp(r, Rank(1)))
    print("forms knock-on:", holds_node(xs, m), holds_node(xs, Node(3)))
    b = Bag[Node]()
    b.put(Node(5))
    first = b.first()
    first.n = 6  # mutate through the bound name, observe through the bag
    print("forms first:", first_is(b, first), first_is(b, n), b.items[0].n)
    print("forms head:", head_is(xs, n), head_is(xs, m))
    sh = Shelf[Node]()
    sh.items.append(Node(0))
    kept = sh.items[0]
    kept.n = 7  # mutate through the bound name, observe through the shelf
    print("forms shelf:", sh.first_is(kept), sh.first_is(n), sh.items[0].n)
    print("forms property:", sh.front_is(kept), sh.front_is(n))
    print("forms sub bound:", sub_is_node(s, s), sub_is_node(s, n))
    o: Node | None = None
    q: Node | None = None
    print("forms both none:", same_opt(o, q), same_opt(o, n))
    print("forms none bound:", str_is_none("a"), node_is_none(n))
    print("forms chain none bound:", chain_is_none(n), chain_is_none(s))
    cr = Crate[Holder]()
    cr.items.append(Holder(Node(0)))
    held = cr.items[0]
    held.child.n = 8  # mutate through the bound name, observe through the crate
    print("forms member:", cr.has(held.child), cr.has(n), cr.items[0].child.n)
    # exception objects, StopIteration included, and a caught one: the
    # mutable catch reference binds the generic parameter
    ve = ValueError("x")
    print("forms exception:", same(ve, ve), same(ve, ValueError("x")))
    try:
        raise ValueError("c")
    except ValueError as ce:
        print("forms caught exception:", same(ce, ce), same(ce, ve))  # tpyc: ok
    si = StopIteration()
    print("forms stop iteration:", same(si, si), same(si, StopIteration()))
    ls = [Node(1)]
    ls2 = ls
    ls2.append(Node(2))
    print("forms list operands:", same_list(ls, ls2), same_list(ls, xs), len(ls))
    # the user's `same_object` is not the identity helper
    print("forms user same_object:", same(n, n), same(n, m), same_object(n, n))
