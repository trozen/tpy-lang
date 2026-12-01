# What a binding is: a construction of an `@native` class binds its C++
# constructor (a TPy subclass inheriting a native `__init__` constructs the
# class TPy writes); an unnamed `function=True` member is the free function
# of its own name at every call form. What a binding writes is read off
# the members of its parameter's type, as the twin's body would use them:
# `__init__` is no member of an instance, a property setter is, a member
# `@readonly` by inference counts once inferred, and a view, an inherited
# field or a custom iterator protocol lends what its members lend.
__tpy__ = {"includes": ["native_types.hpp"]}
from typing import Iterator, Protocol
from tpy import Own, Span, ValueType, auto_readonly, int32, readonly
from tpy.extern import native
import native_lib
from native_lib import Gauge, read_gauge
from part_lent import Cell


@native
class VecConsumer:
    n: int32

    def __init__(self, xs: list[int32]) -> None: ...

    def take(self, xs: list[int32]) -> int32: ...


@native
class IntHolder:
    got: int32

    def __init__(self, v: Own[int32]) -> None: ...

    def take_i(self, v: Own[int32]) -> None: ...


class AppError(ValueError):
    pass


def constructions() -> None:
    # the C++ constructor is a template: the literal takes its type, as at
    # the method
    c = VecConsumer([1, 2, 3])  # tpyc: ok
    print("members: ctor", c.n, c.take([4, 5]))
    i = 5
    # a by-value `Own[int32]` passes in place, as at the method
    h = IntHolder(i)  # tpyc: ok
    h.take_i(i + 1)
    print("members: ctor own", h.got, i)
    try:
        # a TPy subclass of a native exception: the class TPy writes
        raise AppError("boom")  # tpyc: ok
    except AppError as e:
        # `str(e)`: `print(e)` shows the object
        # (BUGS.md#print-exception-subclass-object-repr)
        print("members: subclass", str(e))


@native
class UnnamedEq:
    v: int32

    def __init__(self, v: int32) -> None: ...

    @native(function=True)
    def __eq__(self, other: UnnamedEq) -> bool: ...


@native
class IntBag:
    def __init__(self) -> None: ...

    @native(function=True)
    def bag_iter(self) -> Iterator[int32]: ...


@native
def sum_it(it: Iterator[int32]) -> int32: ...


def spellings() -> None:
    a = UnnamedEq(1)
    b = UnnamedEq(1)
    # the operator and the explicit call: the free function `__eq__`
    print("members: unnamed eq", a == b, a.__eq__(b))  # tpyc: ok
    bag = IntBag()
    # an unnamed free-function method passed on: `bag_iter(bag)`
    print("members: unnamed iter", sum_it(bag.bag_iter()))  # tpyc: ok


@native
class RoWithInit:
    def __init__(self) -> None: ...

    @readonly
    def count(self) -> int32: ...


@native
def use_ro(r: RoWithInit) -> int32: ...


@native
class PropRec:
    def __init__(self) -> None: ...

    @property
    def val(self) -> int32: ...

    @val.setter
    def val(self, v: int32) -> None: ...


@native
def bump_prop(r: PropRec) -> None: ...


def ro_init(r: RoWithInit) -> int32:
    # a binding's reference parameter is written unless spelled
    # `readonly[...]`: `r` is mutable, whatever `RoWithInit`'s members are
    return use_ro(r)  # tpyc: ok


def prop_set(r: PropRec) -> None:
    # a reference parameter of a binding: `r` is mutable
    bump_prop(r)  # tpyc: ok


def gauge_late(g: Gauge) -> int32:
    # a binding's reference parameter is written unless spelled
    # `readonly[...]`: `g` is mutable, though `Gauge.read` is `@readonly`
    return read_gauge(g)  # tpyc: ok


class Peekable(Protocol):
    @readonly
    def peek(self) -> int32: ...


class PeekList(list[int32]):
    @readonly
    def peek(self) -> int32:
        return len(self)


@native("peek_of")
def bind_peek(p: Peekable) -> int32: ...


def summaries() -> None:
    print("members: ro init", ro_init(RoWithInit()))
    r = PropRec()
    prop_set(r)
    print("members: prop", r.val)
    print("members: inferred ro", gauge_late(Gauge()), native_lib.warm(Gauge()))
    xs = PeekList()
    xs.append(10)
    it = iter(xs)
    # the borrowed-container warning reads the binding's signature, not the
    # argument's `@readonly` member
    # (BUGS.md#borrow-warning-binding-reads-signature)
    print("members: twin peek", bind_peek(xs), next(it, -1))  # tpyc: warning(/Passing borrowed container 'xs' to non-readonly parameter 'p'/)


@native(borrowing_view=True)
class Cursor(ValueType):
    pass


@native
class Buffer:
    v: int32

    def __init__(self) -> None: ...

    def cursor(self) -> Cursor: ...


@native
def fill_cursor(c: Cursor) -> None: ...


def forward_cursor(c: Cursor) -> None:
    # an opaque view with no element argument may reach anything
    fill_cursor(c)  # tpyc: ok


class W(ValueType):
    s: Span[int32]

    def __init__(self, s: Span[int32]) -> None:
        self.s = s


@native
def zero_w(t: tuple[native_lib.W, W]) -> None: ...


class CellIter(Iterator[Cell], Protocol):
    pass


@native("change_walk")
def change_cells(it: CellIter) -> None: ...


class Parent[T: ValueType](ValueType):
    data: T

    def __init__(self, data: T) -> None:
        self.data = data


class Child[T](Parent[Span[T]]):
    pass


@native
def fill_child(c: Child[int32]) -> None: ...


class OW[T: ValueType](ValueType):
    s: T

    def __init__(self, s: T) -> None:
        self.s = s


@native
class OwnSpanBag:
    v: int32

    def __init__(self) -> None: ...

    @auto_readonly
    def box(self) -> auto_readonly[OW[Own[Span[int32]]]]: ...


@native
def fill_own(w: OW[Own[Span[int32]]]) -> None: ...


def fill_owned(b: OwnSpanBag) -> None:
    # an `Own[Span[int32]]` field is read in its storage form, a `Span`:
    # the binding writes through it, so `b` stays mutable
    fill_own(b.box())  # tpyc: ok


class GBox[T]:
    item: T

    def __init__(self, item: Own[T]) -> None:
        self.item = item


class CellBox(GBox[Cell]):
    pass


@native
def poke_item(b: CellBox) -> None: ...


def views() -> None:
    buf = Buffer()
    forward_cursor(buf.cursor())
    print("members: opaque view", buf.v)
    ns = [1, 2]
    # two records named `W`, one per module: each answers for itself
    zero_w((native_lib.W(3), W(ns)))  # tpyc: ok
    print("members: same name", ns[0], ns[1])
    cs = [Cell(1)]
    # an iterator protocol inheriting `Iterator[Cell]` lends the cells
    it = iter(cs)
    change_cells(it)  # tpyc: ok
    print("members: iter protocol", cs[0].v)
    ms = [5, 6]
    # a field inherited from a generic ValueType base, at its arguments
    fill_child(Child[int32](ms))  # tpyc: ok
    print("members: inherited view field", ms[0], ms[1])
    b = CellBox(Cell(2))
    # a field a generic record base declares, at `Cell`
    poke_item(b)  # tpyc: ok
    print("members: generic base field", b.item.v)
    ob = OwnSpanBag()
    fill_owned(ob)
    print("members: own field", ob.v)


def main() -> None:
    constructions()
    spellings()
    summaries()
    views()
