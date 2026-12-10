# A callable's `Rec | None` result borrows its arguments (`Rec*`) as its def
# twin's does, at `Fn` and `Callable` alike, written through so a copy shows.
from typing import Callable
from tpy import Fn, int32
from fixtures import Rec, pick, drop
import part_frames
import part_generic
import part_guards
import part_open
import part_shapes


def through_fn(f: Fn[[Rec], Rec | None], a: Rec) -> None:
    r = f(a)  # tpyc: type(/Rec \| None/)
    if r is not None:
        r.n += 1


def through_cb(f: Callable[[Rec], Rec | None], a: Rec) -> None:
    r = f(a)  # tpyc: type(/Rec \| None/)
    if r is not None:
        r.n += 10


# free function: a def callee at Fn and at Callable aliases the argument.
def sec_free() -> None:
    a = Rec(1)
    through_fn(pick, a)  # tpyc: ok
    through_cb(pick, a)  # tpyc: ok
    through_fn(drop, a)
    print("free:", a.n)


class Holder:
    def __init__(self, f: Callable[[Rec], Rec | None]) -> None:
        self.f = f

    def bump(self, a: Rec) -> None:
        r = self.f(a)  # tpyc: ok
        if r is not None:
            r.n += 2

    def bump_fn(self, g: Fn[[Rec], Rec | None], a: Rec) -> None:
        r = g(a)  # tpyc: ok
        if r is not None:
            r.n += 20


class Bumped:
    seen: int32

    def __init__(self, f: Callable[[Rec], Rec | None], a: Rec) -> None:
        r = f(a)  # tpyc: ok
        if r is not None:
            r.n += 3
        self.seen = a.n


# method: a Callable field and an Fn parameter called from methods.
def sec_method() -> None:
    a = Rec(1)
    h = Holder(pick)
    h.bump(a)
    h.bump_fn(pick, a)
    print("method:", a.n)


# constructor: a Callable parameter called from __init__ (an Fn one is
# BUGS.md#plain-ctor-fn-param-no-template-head).
def sec_ctor() -> None:
    a = Rec(1)
    b = Bumped(pick, a)
    print("ctor:", a.n, b.seen)


# block-local bind: the result first bound inside a block.
def block(f: Fn[[Rec], Rec | None], a: Rec, go: bool) -> None:
    if go:
        r = f(a)  # tpyc: ok
        if r is not None:
            r.n += 4


def sec_block() -> None:
    a = Rec(1)
    block(pick, a, True)
    print("block:", a.n)


# tuple: the result unpacked from a tuple with another value.
def tup(f: Callable[[Rec], Rec | None], a: Rec) -> None:
    r, k = f(a), 5  # tpyc: ok
    if r is not None:
        r.n += k


def sec_tuple() -> None:
    a = Rec(1)
    tup(pick, a)
    print("tuple:", a.n)


# ternary: the call on one arm of a conditional expression.
def tern(f: Fn[[Rec], Rec | None], a: Rec, go: bool) -> None:
    r = f(a) if go else None  # tpyc: ok
    if r is not None:
        r.n += 6


def sec_ternary() -> None:
    a = Rec(1)
    tern(pick, a, True)
    tern(pick, a, False)
    print("ternary:", a.n)


def main() -> None:
    sec_free()
    sec_method()
    sec_ctor()
    sec_block()
    sec_tuple()
    sec_ternary()
    part_frames.main()
    part_generic.main()
    part_shapes.main()
    part_open.main()
    part_guards.main()


main()
