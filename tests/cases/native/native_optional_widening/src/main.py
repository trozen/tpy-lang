# A @native function takes a widened `X | None` as the TPy function with its
# signature does: the C++ it calls gets the type the binding declares.
__tpy__ = {"includes": ["native_types.hpp"]}
from tpy import Own, dispatch, int8, int32, int64
from tpy.extern import native


@native("nw::half")
def half(v: int64 | None) -> int64: ...


# one binding of a C++ name with an overload per width: the declared one runs
@native("nw::width")
def width64(v: int64 | None) -> int32: ...


# an overload per width behind an owning parameter, in both spellings
@native("nw::width_own")
def width_own(v: Own[int64 | None]) -> int32: ...
@native("nw::width_own_payload")
def width_own_payload(v: Own[int64] | None) -> int32: ...


# the two overloads bound as a set: an exact argument and a widened one
@dispatch
@native("nw::width")
def width(v: int32 | None) -> int32: ...
@dispatch
@native("nw::width")
def width(v: int64 | None) -> int32: ...


@native("nw::Base")
class Base:
    n: int32

    def __init__(self): ...


@native("nw::Derived")
class Derived(Base):
    def __init__(self): ...


@native("nw::bump")
def bump(v: Base | None) -> None: ...


def numbers(p: int32 | None, q: int8 | None, r: int64 | None) -> None:
    print("half", half(p), half(q))  # tpyc: ok
    print("declared overload", width64(p), width64(r))  # tpyc: ok
    print("owned", width_own(p), width_own_payload(p))  # tpyc: ok
    print("dispatch", width(q), width(p), width(r))  # tpyc: ok


def classes(d: Derived | None) -> None:
    bump(d)  # tpyc: ok
    print("class", "none" if d is None else str(d.n))


def main() -> None:
    numbers(2147483647, 100, 9)
    numbers(None, None, None)
    classes(Derived())
    classes(None)


main()
