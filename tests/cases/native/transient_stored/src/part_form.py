# A text literal at a binding's `StrView` parameter arrives as a
# `std::string_view`: C++ that deduces or overloads sees no character array.
__tpy__ = {"includes": ["native_types.hpp"]}
from typing import Iterator
from tpy import Own, StrView, int32, readonly
from tpy import StrView as SV
from tpy.extern import cpp_template, native


# 1: a `std::string_view`, 2: an optional of one, 0: anything else
@native("form::kind")
def kind(s: StrView) -> int32: ...


@cpp_template("::form::kind({0})")
def kind_optional(s: StrView | None) -> int32: ...


@native("form::pick")
def pick(s: StrView) -> int32: ...


# the same three over an owned view
@cpp_template("::form::kind({0})")
def kind_own(s: Own[StrView]) -> int32: ...


@cpp_template("::form::pick({0})")
def pick_own(s: Own[StrView]) -> int32: ...


@cpp_template("::form::kind({0})")
def kind_own_optional(s: Own[StrView | None]) -> int32: ...


@native("form::extent")
def extent(s: StrView) -> int32: ...


@cpp_template("static_cast<int32_t>(*({0}.data() + 1))")
def second(s: StrView) -> int32: ...


@cpp_template("::form::kind({1} ? {0} : {2}.front())")
def choose(s: StrView, flag: bool, other: list[str]) -> int32: ...


@native("form::owned")
def owned(s: str) -> int32: ...


@native("form::Box")
class Box:
    def __init__(self) -> None: ...

    @cpp_template("({self} + {0})")
    @readonly
    def __add__(self, s: StrView) -> int32: ...

    @cpp_template("{self}[{0}]")
    @readonly
    def __getitem__(self, s: StrView) -> int32: ...

    @native("has")
    @readonly
    def __contains__(self, s: StrView) -> bool: ...

    @cpp_template("{self}.drop({0})")
    def __delitem__(self, s: StrView) -> None: ...

    # 1: dropped by the view overload, 0: by the `bool` one
    @cpp_template("{self}.dropped")
    @readonly
    def dropped(self) -> int32: ...


class Kinds:
    bare: int32
    explicit: int32

    # constructor body: both spellings
    def __init__(self) -> None:
        self.bare = pick("abc")
        self.explicit = kind(StrView("abc"))


def function(flag: bool, other: list[str]) -> None:
    # a deduced parameter: literal, explicit, import alias
    print("function kind", kind("abc"), kind(StrView("abc")), kind(SV("abc")))
    # an overload set in C++ only
    print("function pick", pick("abc"), pick(StrView("abc")), pick(SV("abc")))
    # an Optional parameter, both spellings: the engaged optional
    print("function optional", kind_optional("abc"),
          kind_optional(StrView("abc")))
    # an owned view, an Optional one included, both spellings
    print("function own", kind_own("abc"), kind_own(StrView("abc")),
          pick_own("abc"), pick_own(StrView("abc")),
          kind_own_optional("abc"), kind_own_optional(StrView("abc")))
    # a span and `.data()`: the text without its terminator
    print("function extent", extent("abc"), extent(StrView("abc")), second("abc"))
    # ... and a NUL inside it
    print("function nul", extent("a\0b"), extent(StrView("a\0b")))
    # a C++ conditional over the argument is a view, not a new string
    print("function choose", choose("abc", True, other), choose("abc", False, other))
    # a `str` parameter over `const std::string&` takes the literal itself
    print("function owned", owned("abc"), owned(StrView("abc")))
    b = Box()
    # operator, subscript and membership test, as their explicit calls
    print("function operators", b + "abc", b["abc"], "abc" in b,
          b.__add__("abc"), b.__getitem__("abc"), b.__contains__("abc"))
    # `del`, as the subscript
    del b["abc"]
    print("function del", b.dropped())


def generator(flag: bool, other: list[str]) -> Iterator[int32]:
    # the same calls, a suspension on each side
    yield kind("abc")
    yield kind(StrView("abc"))
    yield kind(SV("abc"))
    yield kind(StrView("abc") if flag else StrView("d"))
    yield pick("abc")
    yield pick(StrView("abc"))
    yield pick(SV("abc"))
    yield pick(StrView("abc") if flag else StrView("d"))
    yield kind_optional("abc")
    yield kind_optional(StrView("abc"))
    yield kind_own("abc")
    yield kind_own(StrView("abc"))
    yield pick_own("abc")
    yield pick_own(StrView("abc"))
    yield kind_own_optional("abc")
    yield kind_own_optional(StrView("abc"))
    yield extent("abc")
    yield extent(StrView("abc"))
    yield second("abc")
    yield choose("abc", True, other)
    yield choose("abc", False, other)
    yield owned("abc")
    yield owned(StrView("abc"))
    b = Box()
    yield b + "abc"
    yield b["abc"]
    yield 1 if "abc" in b else 0


def main() -> None:
    other = ["other"]
    function(True, other)
    k = Kinds()
    print("constructor", k.bare, k.explicit)
    print("generator", list(generator(True, other)))
