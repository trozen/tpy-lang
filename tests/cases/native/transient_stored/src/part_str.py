# `StrView("text")` at a binding's `str` parameter keeps arriving as the text:
# C++ that takes a `const std::string&` accepts no `std::string_view`.
__tpy__ = {"includes": ["native_types.hpp"]}
from typing import Iterator
from tpy import Own, StrView, dispatch, int32, readonly
from tpy.extern import cpp_template, native


@native("form::owned")
def owned(s: str) -> int32: ...


# 1: the view overload, 0: the `bool` one
@cpp_template("::form::pick({0})")
def pick_own(s: Own[str]) -> int32: ...


# 1: the string overload, 2: the integer one
@dispatch
@native("form::either")
def either(x: str) -> int32: ...
@dispatch
@native("form::either")
def either(x: int32) -> int32: ...


@native("form::Text")
class Text:
    def __init__(self) -> None: ...

    @cpp_template("({self} + {0})")
    @readonly
    def __add__(self, s: str) -> int32: ...

    @native("has")
    @readonly
    def __contains__(self, s: str) -> bool: ...


def function(flag: bool) -> None:
    t = Text()
    # operator and membership test
    print("str operators", t + StrView("abc"), StrView("abc") in t)
    # a conditional and an `or` of two
    print("str select", owned(StrView("abc") if flag else StrView("d")),
          owned(StrView("") or StrView("abc")))
    # an owned parameter over a bool / view overload set
    print("str own", pick_own(StrView("abc")))
    # an overload set on both sides
    print("str either", either(StrView("abc")), either(3))


def generator(flag: bool) -> Iterator[int32]:
    # the same calls in a frame
    t = Text()
    yield t + StrView("abc")
    yield 1 if StrView("abc") in t else 0
    yield owned(StrView("abc") if flag else StrView("d"))
    yield owned(StrView("") or StrView("abc"))
    yield pick_own(StrView("abc"))
    yield either(StrView("abc"))


def main() -> None:
    function(True)
    print("str generator", list(generator(True)))
