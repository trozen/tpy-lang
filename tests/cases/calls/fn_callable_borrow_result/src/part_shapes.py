# fn_callable_borrow_result: union and tuple results borrow element-wise;
# `Own[...]` is the owning spelling, which a factory feeds.
from typing import Callable
from tpy import Fn, Own, int32
from fixtures import Rec, Other, pick, pick_other, pair, tag, mk

type Expr = int | list[Expr]

shared: Expr = [1, 2]


def either(f: Fn[[Rec, Other], Rec | Other], a: Rec, o: Other) -> None:
    r = f(a, o)  # tpyc: ok
    if isinstance(r, Rec):
        r.n += 1
    else:
        r.s += 1


def tagged(f: Callable[[Rec], tuple[Rec, int32]], a: Rec) -> None:
    r, k = f(a)  # tpyc: ok
    r.n += k


def both(f: Fn[[Rec, Rec], tuple[Rec, Rec] | None], a: Rec, b: Rec) -> None:
    t = f(a, b)  # tpyc: ok
    if t is not None:
        t[0].n += 10
        t[1].n += 20


def peek(f: Fn[[int32], Expr | None], k: int32) -> None:
    # Writing through the narrowed wrapper is
    # BUGS.md#narrowed-wrapper-optional-payload-read-gpp, so this reads only.
    r = f(k)  # tpyc: ok
    print("wrapper:", r is not None)


def bump_opt(r: Rec | None) -> None:
    if r is not None:
        r.n += 1


def as_arg(f: Fn[[Rec], Rec | None], a: Rec) -> None:
    bump_opt(f(a))  # tpyc: ok


def owned(f: Callable[[Rec], Own[Rec | None]], a: Rec) -> Own[Rec | None]:
    return f(a)


# union result: `Rec | Other` is `Union<Rec*, Other*>`.
def sec_union() -> None:
    a = Rec(1)
    o = Other(1)
    either(pick_other, a, o)
    a.n = 0
    either(pick_other, a, o)
    print("union:", a.n, o.s)


# tuple results: `tuple[Rec, int32]` and `tuple[Rec, Rec] | None`.
def sec_tuples() -> None:
    a = Rec(1)
    b = Rec(2)
    tagged(tag, a)
    both(pair, a, b)
    print("tuples:", a.n, b.n)


# owning spelling: the factory's new Rec is the caller's own.
def sec_owning() -> None:
    a = Rec(1)
    r = owned(mk, a)  # tpyc: ok
    if r is not None:
        r.n += 1
        print("owning:", a.n, r.n)


# recursive alias: a lambda returning an existing wrapper borrows it.
def sec_wrapper() -> None:
    peek(lambda k: shared, 3)  # tpyc: ok


# argument position: the result is the argument itself.
def sec_positions() -> None:
    a = Rec(1)
    as_arg(pick, a)
    print("positions:", a.n)


def main() -> None:
    sec_union()
    sec_tuples()
    sec_owning()
    sec_wrapper()
    sec_positions()
