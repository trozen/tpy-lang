# Names in a default bind where the default is written: a caller's local
# spelled like the class does not capture the filled construction, and a
# class body's own nested class is what a bare name there names.
from enum import Enum
from typing import Callable, Iterator
from tpy import ValueType, int64
from durs import Dur as Alias


class Color(Enum):
    RED = 1
    BLUE = 2


class Pt(ValueType):
    v: int64

    def __init__(self, v: int64) -> None:
        self.v = v

    @staticmethod
    def make() -> 'Pt':
        return Pt(5)

    @classmethod
    def build(cls, n: int64 = 6) -> 'Pt':  # tpyc: ok
        return Pt(n)


class Outer:
    class Inner(ValueType):
        v: int64

        def __init__(self, v: int64) -> None:
            self.v = v


class Pair[T: ValueType](ValueType):
    v: T

    def __init__(self, v: T) -> None:
        self.v = v


# a constructor, a nested class, an aliased import, an inferred generic
# class: each filled call spells its class from the root
def by_ctor(a: Pt = Pt(7), k: int64 = 0) -> int64:  # tpyc: ok
    return a.v


def by_nested(a: Outer.Inner = Outer.Inner(8), k: int64 = 0) -> int64:  # tpyc: ok
    return a.v


def by_alias(a: Alias = Alias(9), k: int64 = 0) -> int64:  # tpyc: ok
    return a.ms


def by_generic(a: Pair[int64] = Pair(int64(10)), k: int64 = 0) -> int64:  # tpyc: ok
    return a.v


class Wrapped:
    # an inferred generic class around a class (a static method: a free function's prototype naming `Pair[Pt]`
    # precedes `Pt`'s value-type trait, BUGS.md#bounded-generic-free-signature-trait-order)
    @staticmethod
    def by_wrapped(a: Pair[Pt] = Pair(Pt(12)), b: Pt = Pt(13),  # tpyc: ok
                   k: int64 = 0) -> int64:
        return a.v.v + b.v


# the filled argument names a constructed class and an enum constant at a
# free function's, a method's and a generator's call
def at_free(a: Pt = Pt(1), c: Color = Color.BLUE) -> int64:  # tpyc: ok
    return a.v + c.value


class Site:
    def __init__(self) -> None:
        pass

    def at_method(self, a: Pt = Pt(2), c: Color = Color.RED) -> int64:  # tpyc: ok
        return a.v + c.value


def at_gen(a: Pt = Pt(3), c: Color = Color.BLUE) -> Iterator[int64]:  # tpyc: ok
    yield a.v + c.value


class Pt2(ValueType):
    v: int64

    def __init__(self, v: int64) -> None:
        self.v = v


class Body:
    m: int64

    class Pt2(ValueType):
        v: int64

        def __init__(self, v: int64) -> None:
            self.v = 40 + v

    # a bare construction of the body's earlier nested class, not the
    # module's `Pt2`
    def __init__(self, m: Pt2 = Pt2(3)) -> None:  # tpyc: ok
        self.m = m.v

    def f(self, x: Pt2 = Pt2(2)) -> int64:  # tpyc: ok
        return x.v

    # a static method parameter default
    @staticmethod
    def s(x: Pt = Pt(11)) -> int64:  # tpyc: ok
        return x.v


def decoy(x: int64) -> Pt:
    return Pt(99)


def shadowed() -> None:
    # Locals spelled like the defaults' classes, declared before the calls.
    Pair: Callable[[int64], Pt] = decoy
    Alias: Callable[[int64], Pt] = decoy
    Pt: Callable[[int64], Pt] = decoy
    print("bind", by_ctor(k=1), by_nested(k=1),
          by_alias(k=1), by_generic(k=1), Wrapped.by_wrapped(k=1))


def shadowed_sites() -> None:
    # Locals spelled like the class and the enum the filled defaults name.
    Pt = 5
    Color = "local"
    for g in at_gen():
        print("sites", at_free(), Site().at_method(), g, Pt, Color)


def main() -> None:
    shadowed()
    shadowed_sites()
    b = Body()
    print("body", b.m, b.f(), Body.s(), Pt.build().v)
