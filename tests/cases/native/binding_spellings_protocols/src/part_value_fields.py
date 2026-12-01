# What a binding writes through a value record parameter: a `@native`
# value class's declared fields and bases are its signature, read as a TPy
# value record's are -- a borrowing field (`Span[int32]`) is written
# through, a scalar or `Own[int32]` field is a copy that writes nothing.
__tpy__ = {"includes": ["native_types.hpp"]}
from tpy import Own, Span, ValueType, auto_readonly, int32
from tpy.extern import native


@native
class NSpan(ValueType):
    s: Span[int32]


class TSpan(ValueType):
    s: Span[int32]

    def __init__(self, s: Span[int32]) -> None:
        self.s = s


@native
class NHold[T: ValueType](ValueType):
    s: T


@native
class NPt(ValueType):
    x: int32


class OwnHold[T: ValueType](ValueType):
    s: T

    def __init__(self, s: T) -> None:
        self.s = s


@native
class SpanBag:
    v: int32

    def __init__(self) -> None: ...

    @auto_readonly
    def nbox(self) -> auto_readonly[NSpan]: ...

    @auto_readonly
    def tbox(self) -> auto_readonly[TSpan]: ...

    @auto_readonly
    def hbox(self) -> auto_readonly[NHold[Span[int32]]]: ...

    @auto_readonly
    def pt(self) -> auto_readonly[NPt]: ...

    @auto_readonly
    def own_int(self) -> auto_readonly[OwnHold[Own[int32]]]: ...


@native
def fill_nspan(w: NSpan) -> None: ...


@native
def fill_tspan(w: TSpan) -> None: ...


@native
def fill_hold(w: NHold[Span[int32]]) -> None: ...


@native
def read_pt(p: NPt) -> int32: ...


@native
def read_own_int(o: OwnHold[Own[int32]]) -> int32: ...


def native_field(b: SpanBag) -> None:
    # a native value class's `Span[int32]` field may be written through:
    # `b` stays mutable, as for its TPy twin below
    fill_nspan(b.nbox())  # tpyc: ok


def twin_field(b: SpanBag) -> None:
    fill_tspan(b.tbox())  # tpyc: ok


def generic_field(b: SpanBag) -> None:
    # a generic native value class's field `s: T`, read at `Span[int32]`
    fill_hold(b.hbox())  # tpyc: ok


def scalar_field(b: SpanBag) -> int32:
    # a native value class whose fields are all scalars is a copy: `b` is
    # const
    return read_pt(b.pt())  # tpyc: ok


def own_int_field(b: SpanBag) -> int32:
    # a field read at `Own[int32]` holds an `int32`, a copy: `b` is const
    return read_own_int(b.own_int())  # tpyc: ok


def main() -> None:
    b = SpanBag()
    native_field(b)
    print("value fields: native", b.v)
    twin_field(b)
    print("value fields: twin", b.v)
    generic_field(b)
    print("value fields: generic", b.v)
    print("value fields: scalar", scalar_field(b), b.v)
    print("value fields: own int", own_int_field(b), b.v)
