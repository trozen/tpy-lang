# A call whose overload C++ picks again renders each literal argument at
# the variant sema picked -- a binding's constructor, free function and
# method alike -- so `"abc"` reaches the `str` variant, not `bool`.
__tpy__ = {"includes": ["native_types.hpp"]}
from tpy import dispatch, int32
from tpy.extern import cpp_template, native


# An exception class: a plain native class's `@dispatch` constructor is
# refused at the construction today
# (BUGS.md#native-dispatch-ctor-rejects).
@native
class PinCtor(Exception):
    n: int32

    @dispatch
    def __init__(self, s: str) -> None: ...

    @dispatch
    def __init__(self, n: bool) -> None: ...


@dispatch
@native
def pin_f(s: str) -> int32: ...


@dispatch
@native
def pin_f(n: bool) -> int32: ...


@native
class PinM:
    def __init__(self) -> None: ...

    @dispatch
    def g(self, s: str) -> int32: ...

    @dispatch
    def g(self, n: bool) -> int32: ...


@dispatch
def twin_f(s: str) -> int32:
    return 1


@dispatch
def twin_f(n: bool) -> int32:
    return 2


class TwinM:
    k: int32

    def __init__(self) -> None:
        self.k = 0

    @dispatch
    def g(self, s: str) -> int32:
        return 1

    @dispatch
    def g(self, n: bool) -> int32:
        return 2


@native
class PinOne:
    n: int32

    def __init__(self, s: str) -> None: ...


@dispatch
@cpp_template("pin_len({0})")
def tmpl_pick(s: str) -> int32: ...


@dispatch
@cpp_template("pin_flag({0})")
def tmpl_pick(n: bool) -> int32: ...


def main() -> None:
    # pinned: the constructor, free function and method sets C++ resolves
    c = PinCtor("abc")  # tpyc: ok
    print("pins: ctor", c.n)
    print("pins: free", pin_f("abc"), twin_f("abc"))  # tpyc: ok
    m = PinM()
    t = TwinM()
    print("pins: method", m.g("abc"), t.g("abc"))  # tpyc: ok
    # a keyword literal is pinned as a positional one
    print("pins: keyword", pin_f(s="abc"), m.g(s="abc"), twin_f(s="abc"), t.g(s="abc"))  # tpyc: ok
    # no set to resolve: a lone constructor, a template TPy picks per variant
    one = PinOne("abcd")  # tpyc: ok
    print("pins: lone ctor", one.n)
    print("pins: template", tmpl_pick("ab"), tmpl_pick(True))  # tpyc: ok
