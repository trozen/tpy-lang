# A subclass Optional at a parameter written `P[T] | None` or `T | None`, a pointer where
# `T` is a class, and at a protocol's parameters: the same object, so the caller sees the writes.
from typing import Iterator, Protocol
from tpy import ReferenceType, dispatch, int32, int64, readonly
from part_classes import A, B, bump, look


class P[T]:
    n: int32

    def __init__(self) -> None:
        self.n = 0


class Q[T](P[T]):
    m: int32

    def __init__(self) -> None:
        super().__init__()
        self.m = 5


class Poker[T]:
    k: int32

    def __init__(self, x: P[T] | None) -> None:
        self.k = 0
        self.poke(x)

    def poke(self, x: P[T] | None) -> None:
        if x is not None:
            x.n += 1


# `T` a number, and `T` a class
def generic_class(q: Q[int32] | None, r: Q[A] | None) -> None:
    Poker[int32](q).poke(q)  # tpyc: ok
    Poker[A](r).poke(r)  # tpyc: ok
    print("generic", -1 if q is None else q.n, -1 if r is None else r.n)


class Taker[T](Protocol):
    def take(self, x: P[T] | None) -> None: ...


class TakesInt:
    def take(self, x: P[int32] | None) -> None:
        if x is not None:
            x.n += 1


class Bumper(Protocol):
    def bump_it(self, v: A | None) -> None: ...


class Bumps:
    def bump_it(self, v: A | None) -> None:
        bump(v)


class Keyed(Protocol):
    def __getitem__(self, k: A | None) -> int32: ...


class Table:
    def __getitem__(self, k: A | None) -> int32:
        return look(k)


def protocol(t: Taker[int32], q: Q[int32] | None) -> None:
    t.take(q)  # tpyc: ok
    print("protocol", -1 if q is None else q.n)


def protocol_plain(t: Bumper, s: Keyed, b: B | None) -> None:
    t.bump_it(b)  # tpyc: ok
    print("protocol", look(b), s[b])  # tpyc: ok


# the variant `v: A | None` stays a candidate while `[]` is typed, beside one that
# takes any type
class Picks:
    k: int32

    def __init__(self) -> None:
        self.k = 0

    @dispatch
    def pick(self, v: A | None, xs: list[int64]) -> str:
        return "A"
    @dispatch
    def pick[T](self, v: T, xs: list[str]) -> str:
        return "T"


def picked(s: Picks, b: B | None) -> None:
    print("picked", s.pick(b, []), s.pick(b, [1]))  # tpyc: ok


# `T | None` at `T = A`: a constructor, a method, a @dispatch method and a generator take
# the object itself, as they take a plain `B`
class Seen[T: ReferenceType]:
    k: int32

    def __init__(self, first: T | None) -> None:
        self.k = 0 if first is None else 1

    def count(self, v: readonly[T] | None) -> None:
        self.k += 0 if v is None else 1

    def same(self, v: T | None, w: T | None) -> bool:
        return v is w

    def absent(self, v: T | None) -> Iterator[bool]:
        yield v is None

    @dispatch
    def kind(self, v: str) -> str:
        return "str"
    @dispatch
    def kind(self, v: T | None) -> str:
        return "T"


def bare(b: B | None, a: A | None, p: B) -> None:
    s = Seen[A](b)  # tpyc: ok
    s.count(b)  # tpyc: ok
    print("bare", s.same(b, a), s.same(p, a), s.k, s.kind(b), s.kind("x"))  # tpyc: ok
    for x in s.absent(b):  # tpyc: ok
        print("bare generator", x)


# at `T = B | None` the variant `T | None` holds no pointer to a `B`: the other one runs
class Nested[T]:
    @dispatch
    def pick(self, v: A | None) -> str:
        return "A"
    @dispatch
    def pick(self, v: T | None) -> str:
        return "T"


class NestedB(Nested[B | None]):
    pass


class C(B):
    pass


def nested(s: NestedB, c: C | None) -> None:
    print("nested", s.pick(c))  # tpyc: ok


class Puts[T](Protocol):
    def put(self, v: T | None) -> None: ...


class PutsA:
    def put(self, v: A | None) -> None:
        bump(v)


def bare_protocol(s: Puts[A], b: B | None) -> None:
    s.put(b)  # tpyc: ok
    print("bare protocol", look(b))


def main() -> None:
    b = B(1)
    bare(b, b, b)
    bare(None, b, b)
    bare_protocol(PutsA(), b)
    bare_protocol(PutsA(), None)
    nested(NestedB(), C(1))
    nested(NestedB(), None)
    generic_class(Q[int32](), Q[A]())
    generic_class(None, None)
    protocol(TakesInt(), Q[int32]())
    protocol(TakesInt(), None)
    protocol_plain(Bumps(), Table(), B(1))
    protocol_plain(Bumps(), Table(), None)
    picked(Picks(), B(1))
    picked(Picks(), None)
