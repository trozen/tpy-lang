# Bindings at the truth positions sema spells as the explicit call: a
# list-deriving binding tests its list base (not a host member named
# `__bool__`), a host C int a template or a free function returns is the
# declared bool, a union's binding member answers by its binding whatever
# the order of the other members.
from enum import Enum
from typing import Literal, Self
from tpy import Own, dispatch, int32, copy
from tpy.extern import native, cpp_template
from fixtures import Flag


@native
class Bags(list[int32]):
    pass


@native
class Number:
    @cpp_template("{self}.as_int()")
    def __bool__(self) -> bool: ...


@native("Number")
class NumberFn:
    @native("number_value", function=True)
    def __bool__(self) -> bool: ...


class Color(Enum):
    RED = 1


def colors(u: Color | Flag) -> bool:
    return bool(u)  # tpyc: ok


def shared(u: Flag | Literal["a"] | Literal["b"]) -> bool:
    # members sharing a C++ type are told apart by alternative index: the
    # active Flag answers by its renamed binding
    return bool(u)  # tpyc: ok


class TwoLens:
    # a consuming `__len__` with a required argument first, a plain one
    # second: C++ `size()` forwards to the plain one
    @dispatch
    def __len__(self: Own[Self], k: int32) -> int32:
        return k

    @dispatch
    def __len__(self) -> int32:
        return 3


@cpp_template("static_cast<int32_t>(({0}).size())")
def cpp_size(x: TwoLens) -> int32: ...


def main() -> None:
    b = Bags()
    # the inherited list's emptiness
    print("list base:", len(b), bool(b), 1 if b else 0)  # tpyc: ok
    n = Number()
    print("C int result template:", n.__bool__() == True, bool(n) == True)  # tpyc: ok
    print("C int result function:", NumberFn().__bool__() == True)
    f = Flag(False)
    print("enum union member:", colors(copy(f)), colors(Color.RED))
    # a folded select's live operand is tested by its renamed binding
    g = Flag(True)
    print("folded select:", bool(True and f), bool(g if True else f),  # tpyc: ok
          not (True and g))
    print("shared C++ type union:", shared(copy(f)), shared(copy(g)))
    # a value select of two fresh list-deriving bindings, tested by the
    # inherited list's emptiness
    picked = Bags() or Bags()  # tpyc: ok
    print("fresh binding select:", len(picked))
    print("size() over a plain __len__:", cpp_size(TwoLens()))  # tpyc: ok
