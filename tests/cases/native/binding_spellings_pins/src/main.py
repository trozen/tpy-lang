# A str or float literal an @native @dispatch set pins is built as the literal
# at the picked variant's parameter, so C++ binds that variant, not `bool`.
# Parts: operator chains, and every binding spelling's pins (constructor,
# free function, method, keyword).
__tpy__ = {"includes": ["native_types.hpp"]}
from tpy import Own, StrView, dispatch, int16, int32, pure, readonly
from tpy.extern import native

import part_chains
import part_pins


@dispatch
@native("ls::view")
@pure
def view(v: StrView) -> int32: ...
@dispatch
@native("ls::view")
@pure
def view(v: bool) -> int32: ...
@dispatch
@native("ls::own_str")
@pure
def own_str(v: Own[str]) -> int32: ...
@dispatch
@native("ls::own_str")
@pure
def own_str(v: bool) -> int32: ...
@dispatch
@native("ls::own_view")
@pure
def own_view(v: Own[StrView]) -> int32: ...
@dispatch
@native("ls::own_view")
@pure
def own_view(v: bool) -> int32: ...
@dispatch
@native("ls::own_opt")
@pure
def own_opt(v: Own[str | None]) -> int32: ...
@dispatch
@native("ls::own_opt")
@pure
def own_opt(v: bool) -> int32: ...
@dispatch
@native("ls::own_opt_view")
@pure
def own_opt_view(v: Own[StrView | None]) -> int32: ...
@dispatch
@native("ls::own_opt_view")
@pure
def own_opt_view(v: bool) -> int32: ...
@dispatch
@native("ls::opt_str")
@pure
def opt_str(v: str | None) -> int32: ...
@dispatch
@native("ls::opt_str")
@pure
def opt_str(v: bool) -> int32: ...
@dispatch
@native("ls::opt_float")
@pure
def opt_float(v: float | None) -> int32: ...
@dispatch
@native("ls::opt_float")
@pure
def opt_float(v: bool) -> int32: ...


@native("ls::NK")
class NK:
    def __init__(self, name: StrView, n: int16) -> None: ...

    @dispatch
    @readonly
    @native
    def __lt__(self, x: StrView) -> bool: ...
    @dispatch
    @readonly
    @native
    def __lt__(self, x: bool) -> bool: ...
    @dispatch
    @readonly
    @native
    def __gt__(self, x: StrView) -> bool: ...
    @dispatch
    @readonly
    @native
    def __gt__(self, x: bool) -> bool: ...
    @dispatch
    @readonly
    @native
    def __le__(self, x: int16) -> bool: ...
    @dispatch
    @readonly
    @native
    def __le__(self, x: bool) -> bool: ...
    @dispatch
    @readonly
    @native
    def __ge__(self, x: int16) -> bool: ...
    @dispatch
    @readonly
    @native
    def __ge__(self, x: bool) -> bool: ...


def lo() -> Own[NK]:
    return NK("a", 1)


def hi() -> Own[NK]:
    return NK("p", 5)


def view_lit() -> int32:  # tpyc: mir(covered)
    return view("abc")  # subject: the literal's self-typed view at a StrView variant


# The owning and Optional stubs refuse the calling body before its argument
# is read (BUGS.md#mir-native-stub-owning-optional-param); the C++ is the pin.
def owned_lit() -> int32:  # tpyc: mir(uncovered /stub parameter/)
    return own_str("abcd")  # subject: the owned string built at an Own[str] variant


def own_view_lit() -> int32:  # tpyc: mir(uncovered /stub parameter/)
    return own_view("ab")  # subject: the view at an Own[StrView] variant


def own_opt_lit() -> int32:  # tpyc: mir(uncovered /stub parameter/)
    return own_opt("abcde")  # subject: the Optional engaged at Own[str | None]


def own_opt_view_lit() -> int32:  # tpyc: mir(uncovered /stub parameter/)
    return own_opt_view("abcdef")  # subject: engaged at Own[StrView | None]


def opt_str_lit() -> int32:  # tpyc: mir(uncovered /stub parameter/)
    return opt_str("abcdefg")  # subject: engaged at str | None


def opt_float_lit() -> int32:  # tpyc: mir(uncovered /stub parameter/)
    return opt_float(0.5)  # subject: engaged at float | None


def str_chain() -> bool:
    return lo() < "m" < hi() < "z"  # subject: the bound "m" viewed at both dunders


def int_chain(c: bool) -> bool:
    return lo() <= (3 if c else 3) <= hi()  # subject: the bound value cast at both dunders


def main() -> None:
    print("view:", view_lit())
    print("own:", owned_lit(), own_view_lit())
    print("opt:", own_opt_lit(), own_opt_view_lit(), opt_str_lit(), opt_float_lit())
    print("chain:", str_chain(), int_chain(True), int_chain(False))
    part_chains.main()
    part_pins.main()


main()
