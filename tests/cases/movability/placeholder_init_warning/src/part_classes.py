# Which `__init__` runs effects: the warning keys on what the zero-arg
# construction actually runs, field by field.
from dataclasses import dataclass, field
from tpy import Array, ValueType, int32
from fixtures import Noisy


class Inner(ValueType):
    def __init__(self, x: int32) -> None:
        print("inner init", x)
        self.x = x


class Builds(ValueType):
    inner: Inner

    def __init__(self, x: int32 = 0) -> None:
        self.inner = Inner(x)


class Holds(ValueType):
    def __init__(self, n: Noisy) -> None:
        self.n = n


class Tick(ValueType):
    def __init__(self, v: int32 = 0) -> None:
        print("tick init", v)
        self.v = v

    def __eq__(self, other: "Tick") -> bool:
        return self.v == other.v


@dataclass
class Factory(ValueType):
    n: int32
    x: Tick = field(default_factory=Tick)


class Prop(ValueType):
    _x: int32

    def __init__(self, v: int32 = 0) -> None:
        self._x = v
        self.p = v

    @property
    def p(self) -> int32:
        return self._x

    @p.setter
    def p(self, v: int32) -> None:
        print("setter", v)


class Plain(ValueType):
    v: int32

    def __init__(self, v: int32 = 0) -> None:
        self.v = v


class Stores(ValueType):
    inner: Plain

    def __init__(self, v: int32 = 0) -> None:
        self.inner = Plain(v)


def builds(c: bool) -> None:
    # A field built through a constructor that prints.
    if c:  # tpyc: warning(/created empty/)
        q = Builds(1)
    else:
        q = Builds(2)
    print("builds", q.inner.x)


def holds(c: bool) -> None:
    # A required-argument `__init__`: its defaulted constructor builds the field.
    if c:  # tpyc: warning(/created empty/)
        h = Holds(Noisy(1))
    else:
        h = Holds(Noisy(2))
    print("holds", h.n.v)


def factory(c: bool) -> None:
    # A `default_factory` that runs effects.
    if c:  # tpyc: warning(/created empty/)
        f = Factory(1)
    else:
        f = Factory(2)
    print("factory", f.n)


def prop(c: bool) -> None:
    # An `__init__` storing through a property setter runs user code.
    if c:  # tpyc: warning(/created empty/)
        a = Prop(1)
    else:
        a = Prop(2)
    print("prop", a.p)


def stores(c: bool) -> None:
    # A field built through an inert constructor: silent.
    if c:  # tpyc: ok
        s = Stores(1)
    else:
        s = Stores(2)
    print("stores", s.inner.v)


def empty_array(c: bool) -> None:
    # `Array[Noisy, 0]` builds no element: silent.
    if c:  # tpyc: ok
        e = Array[Noisy, 0]()
    else:
        e = Array[Noisy, 0]()
    print("empty", len(e))


class BaseReq(ValueType):
    x: int32

    def __init__(self, x: int32) -> None:
        print("base req", x)
        self.x = x


class SubReq(BaseReq, ValueType):
    pass


def inherited_required(c: bool) -> None:
    # An inherited required-argument `__init__`: the placeholder's
    # defaulted constructor does not run it, so silent.
    if c:  # tpyc: ok
        s = SubReq(10)
    else:
        s = SubReq(20)
    print("inherited_required", s.x)


class Loud(ValueType):
    x: int32

    def __init__(self, x: int32 = 0) -> None:
        print("loud init", x)
        self.x = x


class TakesLoud(ValueType):
    n: int32

    def __init__(self, x: Loud = Loud(9)) -> None:
        self.n = x.x


# Its extra `Loud.__init__()` at module load is the global's own
# (TODO.md "Module scope is the body of __tpy_init").
LOUD = Loud(1)


class Supplies(ValueType):
    t: TakesLoud
    y: int32

    def __init__(self, y: int32 = 0) -> None:
        self.t = TakesLoud(LOUD)
        self.y = y


def supplied_default(c: bool) -> None:
    # A parameter default the construction supplies an argument for never
    # runs: silent.
    if c:  # tpyc: ok
        o = Supplies(3)
    else:
        o = Supplies(4)
    print("supplied_default", o.y, o.t.n)


def main() -> None:
    inherited_required(True)
    supplied_default(True)
    builds(True)
    holds(True)
    factory(True)
    prop(True)
    stores(True)
    empty_array(True)
