# Agreeing arguments and positions the refusal leaves alone: a union and a
# recursive alias holding a reference (both sides a pointer), a nested
# def's local copied from a const parameter, a None-seeded local, and frame
# targets at a `T: ValueType` bound (their frame form); at a class, a write
# through a result or local shows in the caller's object.
from typing import Callable, Iterator
from tpy import int32, ValueType


class C:
    def __init__(self, n: int32) -> None:
        self.n = n


class D:
    def __init__(self, n: int32) -> None:
        self.n = n


type Tree = int32 | list[Tree]


def first[T](xs: list[T]) -> T | None:
    if len(xs) == 0:
        return None
    return xs[0]


def held[T](xs: list[T]) -> bool:
    p: T | None = None
    if len(xs) > 0:
        p = xs[0]
    return p is None


def opt[T](x: T) -> T | None:
    return x


def held_ref[T](xs: list[T]) -> T | None:
    p: T | None = None
    if len(xs) > 0:
        p = xs[0]
    return p


def nested_copy[T](v: T, o: T | None) -> bool:
    def g() -> bool:
        p: T | None = o  # a nested def's local from a const parameter  # tpyc: ok
        return p is None
    return g()


def none_first[T](x: T) -> bool:
    p = None
    p = x  # a None-seeded local takes `x`'s own type  # tpyc: ok
    return p is None


def none_first_ref[T](x: T) -> T | None:
    p = None
    p = x
    return p


def gen_for[T: ValueType](xs: list[T | None]) -> Iterator[bool]:
    for x in xs:  # a frame loop target at a bound, the value form  # tpyc: ok
        yield x is None


def gen_loop_decl[T: ValueType](xs: list[T | None]) -> Iterator[bool]:
    for p in xs:  # a loop target and an assignment bind one frame local  # tpyc: ok
        yield p is None
    p = xs[0]
    yield p is None


def gen_decl[T](o: T | None) -> Iterator[bool]:
    p: T | None = o  # a frame local, the trait form  # tpyc: ok
    yield p is None


def gen_decl_bump[T](o: T | None, bump: Callable[[T], None]
                     ) -> Iterator[bool]:
    p: T | None = o
    if p is not None:
        bump(p)  # writes through the frame local
    yield p is None


def bump(c: C) -> None:
    c.n += 1


def capture[T: ValueType](o: T | None) -> bool:
    match o:
        case p if True:  # a match capture at a bound  # tpyc: ok
            return p is None
    return False


def main() -> None:
    xs: list[C | D] = [C(1)]
    e: list[C | D] = []
    print("union", first(xs) is None, first(e) is None, held(xs), held(e))  # tpyc: ok
    ts: list[Tree] = [1]
    te: list[Tree] = []
    t: Tree = 2
    print("tree", first(ts) is None, held(te), opt(t) is not None)  # tpyc: ok
    c = C(1)
    print("nested copy", nested_copy(c, None), nested_copy(c, c),
          nested_copy(3, None), nested_copy(3, 3))
    print("none first", none_first(c), none_first(3))
    bs: list[bool | None] = [False, None]
    print("frame for", list(gen_for(bs)))
    print("frame loop decl", list(gen_loop_decl(bs)))
    print("frame decl", list(gen_decl(False)), list(gen_decl(c)))
    print("capture", capture(False), capture(3))
    # Each binding aliases the caller's object: a write through it shows.
    cs = [C(1)]
    hr = held_ref(cs)
    if hr is not None:
        hr.n = 40
    print("held alias", cs[0].n)
    rn = none_first_ref(c)
    if rn is not None:
        rn.n = 7
    fb: Callable[[C], None] = bump
    print("none first alias", c.n)
    print("frame decl alias", list(gen_decl_bump(c, fb)), c.n)
