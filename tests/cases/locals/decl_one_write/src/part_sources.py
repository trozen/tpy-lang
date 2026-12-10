# Reassigned declarations from a module global, a narrowed Optional, a
# temporary's accessor, and fresh rebinds after a borrow declaration.
from __future__ import annotations
from tpy import Own, int32, copy
from fixtures import P


class Cat:
    n: int32
    s: str

    def __init__(self, n: int32, s: str) -> None:
        self.n = n
        self.s = s


class Dog:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


class Box:
    v: P
    c: Cat

    def __init__(self, n: int32) -> None:
        self.v = P(n)
        self.c = Cat(n, "box")

    @property
    def pv(self) -> P:
        return self.v


G = P(3)


def mk_box() -> Own[Box]:
    return Box(5)


def from_global(d: P) -> None:
    # A module global, then a parameter.
    x = G  # tpyc: ok
    x.n += 1
    print("from_global", G.n)
    x = d
    x.n += 1


def from_narrowed(o: P | None, d: P) -> None:
    # A narrowed Optional parameter, then a parameter.
    if o is not None:
        x = o  # tpyc: ok
        x.n += 2
        x = d
        x.n += 1
    if o is not None:
        print("from_narrowed", o.n, d.n)


def from_temp_accessor(d: P) -> None:
    # A temporary's accessor, re-pointed before it is read. The warning is
    # right: the binding points into an object that dies with its statement,
    # whether or not a later read reaches it.
    x = mk_box().pv  # tpyc: warning(/Result borrows from temporary receiver object/)
    x = d
    x.n += 10
    print("from_temp_accessor", d.n)


def fresh_rebind(h: Box, flag: bool) -> None:
    # A borrow-declared union rebound to a fresh object in a block.
    u: Cat | Dog = h.c  # tpyc: ok
    if flag:
        u = Cat(99, "fresh_cat_heap_allocated_string_payload")
    if isinstance(u, Cat):
        print("fresh_rebind", u.n, u.s, h.c.n)


def loop_body(h: Box) -> None:
    # A reassigned declaration whose later source is a loop-body local: the
    # local dies each iteration, so the alias is warned (read inside only).
    v = h.pv
    for i in range(2):
        b = Box(i)
        v = b.pv  # tpyc: warning(/'v' will not keep the object it was given/)
        v.n += 10
        print("loop_body", b.v.n)
    print("loop_body", h.v.n)


def pointer_fresh_rebind(h: Box, d: P, flag: bool) -> None:
    # Borrow-declared pointer locals rebound to a fresh object in a block.
    v = h.pv  # tpyc: ok
    if flag:
        v = P(40)
    v.n += 1
    o: P | None = d  # tpyc: ok
    if flag:
        o = P(50)
    if o is not None:
        o.n += 1
        print("pointer_fresh_rebind", v.n, o.n, h.v.n, d.n)


def union_in_branch(h: Box, flag: bool, k: int32) -> None:
    # A borrow union declared inside an `if` and inside a match arm.
    if flag:
        u: Cat | Dog = h.c  # tpyc: ok
        if isinstance(u, Cat):
            u.n += 10
    match k:
        case 1:
            w: Cat | Dog = h.c  # tpyc: ok
            if isinstance(w, Cat):
                w.n += 20
        case _:
            pass
    print("union_in_branch", h.c.n)


def copy_rebind(h: Box, c0: Cat) -> None:
    # The same union local rebound to a copy.
    u: Cat | Dog = h.c
    u = copy(c0)
    if isinstance(u, Cat):
        u.n += 1
        print("copy_rebind", u.n, c0.n)


def main() -> None:
    from_global(P(0))
    from_narrowed(P(1), P(0))
    from_temp_accessor(P(0))
    fresh_rebind(Box(1), True)
    copy_rebind(Box(1), Cat(5, "c0"))
    union_in_branch(Box(1), True, 1)
    loop_body(Box(7))
    pointer_fresh_rebind(Box(1), P(2), True)
