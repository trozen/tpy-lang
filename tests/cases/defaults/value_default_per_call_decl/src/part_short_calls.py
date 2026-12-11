# Per-call defaults no declaration writes, and the orders, C++ short calls
# and zero-argument constructors around them.
from typing import Protocol, overload
from tpy import Array, ValueType, int32, make_default


class Tk(ValueType):
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


class Flag(ValueType):
    on: bool

    def __init__(self, on: bool) -> None:
        self.on = on


class Reader:
    def __init__(self) -> None:
        pass

    # `*args` before a per-call default: the empty pack keeps no C++
    # default either.
    def rest(self, *args: int32, ok: Flag = Flag(False)) -> bool:  # tpyc: ok
        return ok.on

    # Dunders Python calls with their operands only take constant defaults.
    def __enter__(self, c: int32 = 6) -> int32:  # tpyc: ok
        return c

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        pass

    # `k()` is a TPy call: it fills a default the declaration cannot write.
    def __call__(self, ok: Flag = Flag(True)) -> bool:  # tpyc: ok
        return ok.on


class Probe(Protocol):
    def m(self) -> int32: ...


class Ctor:
    n: int32

    # The zero-argument constructor passes each slot in order: the per-call
    # default, then the protocol's null.
    def __init__(self, x: Tk = Tk(17),  # tpyc: ok
                 p: Probe | None = None) -> None:
        self.n = x.n


class Packed(ValueType):
    n: int32

    # The zero-argument constructor passes an empty pack at `*values`, the
    # per-call default, then the protocol's null.
    def __init__(self, *values: int32, n: Tk = Tk(17),  # tpyc: ok
                 p: Probe | None = None) -> None:
        self.n = n.n + len(values)


# Defaults constructing classes that hold each other by value, declared in
# C++ in another order than here: no declaration writes the defaults, so
# no order between the classes is needed for them.
class Sa(ValueType):
    c: 'Sc'

    def __init__(self) -> None:
        self.c = Sc(2)


class Sc(ValueType):
    v: int32

    def __init__(self, v: int32) -> None:
        self.v = v

    def m(self, x: Tk = Tk(5)) -> int32:  # tpyc: ok
        return self.v + x.n


class Sb:
    def __init__(self) -> None:
        pass

    @staticmethod
    def b(x: Sa = Sa()) -> int32:  # tpyc: ok
        return x.c.v


# Each candidate declares `d`, so a call omitting it ranks the candidates
# by the implementation's per-call default and fills it.
@overload
def pick(x: int32, d: Tk = Tk(0)) -> int32: ...
@overload
def pick(x: str, d: Tk = Tk(0)) -> int32: ...
def pick(x: int32 | str, d: Tk = Tk(2)) -> int32:  # tpyc: ok
    return d.n


def main() -> None:
    r = Reader()
    print("reader", r.rest(), r(), r(Flag(False)))
    with r as v:
        print("with", v)
    print("ctor", make_default[Ctor]().n, Ctor(Tk(3)).n)
    packs = Array[Packed, 2]()
    print("packs", make_default[Packed]().n, packs[1].n)
    print("sort", Sa().c.m(), Sb.b())
    print("picked", pick(1))
