# A declaration writes no C++ default for a parameter whose default is
# computed at each call, nor for one before it (C++ defaults are a trailing
# suffix); a TPy call passes them. A default construction meets a
# delegating zero-argument constructor.
from dataclasses import dataclass, field
from typing import Final
from tpy import Array, ValueType, int32, int64, make_default
from durs import Dur


class A:
    N: Final[int64] = 4
    # sums a default does not compute
    N42: Final[int64] = N + 38
    N1: Final[int64] = N + 1


class Other(ValueType):
    x: int64

    def __init__(self, x: int64) -> None:
        self.x = x


# a class declared above, built from a `Final` class constant of another
def read(o: Other = Other(A.N42), m: int64 = A.N1) -> int64:  # tpyc: ok
    return o.x + m


def make_int(o: Other = Other(1)) -> int64:  # tpyc: ok
    return o.x


class Wrap(ValueType):
    o: Other

    def __init__(self, o: Other) -> None:
        self.o = o


# a construction nesting another
def twice(w: Wrap = Wrap(Other(1))) -> int64:  # tpyc: ok
    return w.o.x * 2


class Holder:
    n: int64

    def __init__(self) -> None:
        self.n = make_int()

    # a method default building `Other`
    def more(self, k: Other = Other(1)) -> int64:  # tpyc: ok
        return self.n + k.x


class Flag(ValueType):
    on: bool

    def __init__(self, on: bool) -> None:
        self.on = on


# the suffix rule: `b` is computed at each call, so `b` and `a` are left
# out of the declaration and the constant `c` is kept
def suffix(a: int32 = 1, b: Flag = Flag(True), c: int32 = 3) -> int32:  # tpyc: ok
    return a + c if b.on else 0


class Tick(ValueType):
    n: int64

    def __init__(self, n: int64) -> None:
        self.n = n


class Outer:
    class In:
        def __init__(self) -> None:
            pass

    k: 'K'  # holds a K by value: C++ declares Outer after K

    def __init__(self) -> None:
        self.k = K()


class K(ValueType):
    d: Dur

    # the zero-argument C++ constructor delegates with `Dur(7)`, defined
    # after every declaration
    def __init__(self, d: Dur = Dur(7)) -> None:  # tpyc: ok
        self.d = d


class Base:
    n: int64

    def __init__(self, n: Tick = Tick(2)) -> None:  # tpyc: ok
        self.n = n.n


class Derived(Base):
    # the base part is default-constructed through its constructor
    def __init__(self) -> None:  # tpyc: warning(/does not call 'super\(\).__init__\(...\)'/)
        pass


class Ticks:
    n: int64

    # all-defaulted, computed at each call: the class is default
    # constructible through the delegating `Ticks()`
    def __init__(self, n: Tick = Tick(3)) -> None:  # tpyc: ok
        self.n = n.n

    def __eq__(self, other: 'Ticks') -> bool:
        return self.n == other.n

    def __hash__(self) -> int:
        return hash(self.n)


@dataclass
class Cfg:
    # a factory constructing a class whose default is computed at each
    # call: spelled `Ticks()`, the delegating constructor
    t: Ticks = field(default_factory=Ticks)  # tpyc: ok
    d: list[int64] = field(default_factory=list)


class Shows(ValueType):
    n: int64

    def __init__(self, n: int64) -> None:
        self.n = n

    # `s(1)` is a TPy call: it passes `t`
    def __call__(self, x: int64, t: Tick = Tick(2)) -> int64:  # tpyc: ok
        return x + t.n


class Loc(ValueType):
    v: int64
    # Held by value, left default-constructed (CPython builds no `User`
    # here, defined later).
    u: 'User'

    def __init__(self, v: int64) -> None:  # tpyc: warning(/field 'u' is not initialized/)
        self.v = v


def helper(l: Loc = Loc(2)) -> int64:  # tpyc: ok
    return l.v


class User(ValueType):
    n: int64

    def __init__(self) -> None:
        self.n = 1

    # `Loc`'s constructor, declared before `User`, whose field holds one
    def m(self, k: Loc = Loc(2)) -> int64:  # tpyc: ok
        return helper(k) + self.n


def main() -> None:
    print("header", read(), twice(), Holder().n, Holder().more(), suffix(),
          User().m())
    ks = Array[K, 3]()
    d = Derived()
    print("ctor", K().d.ms, make_default[K]().d.ms, ks[2].d.ms,
          isinstance(d, Base))
    s = Shows(2)
    c = Cfg()
    c.d.append(4)
    print("calls", c.t.n, c.d[0], s(1), Ticks().n, make_default[Ticks]().n)
