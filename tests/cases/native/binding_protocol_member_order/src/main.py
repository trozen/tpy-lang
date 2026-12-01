# What a binding may write through a protocol parameter does not depend on
# the order the protocol's members are declared in: AB and BA list the same
# two members, which reach one protocol at two instantiations (P[int32]
# and, through it, P[str]). P reached again at other type arguments is
# read conservatively whichever instantiation the walk entered first, so
# both orders bind the forwarded argument mutably (2 2), as on master.
__tpy__ = {"includes": ["native_types.hpp"]}
from typing import Protocol
from tpy import Own, int32, readonly
from tpy.extern import cpp_template, native
from part_shapes import main as shapes_main


class P[T](Protocol):
    @readonly
    def again(self) -> "P[int32]": ...


class AB(Protocol):
    @readonly
    def a(self) -> P[int32]: ...
    @readonly
    def b(self) -> P[str]: ...


class BA(Protocol):
    @readonly
    def b(self) -> P[str]: ...
    @readonly
    def a(self) -> P[int32]: ...


@native("mut_of")
def native_ab(x: AB) -> int32: ...


@native("mut_of_ba")
def native_ba(x: BA) -> int32: ...


@native
class Probe:
    def __init__(self) -> None: ...
    def m(self, x: AB) -> int32: ...
    def m_ba(self, x: BA) -> int32: ...


@cpp_template("(std::is_const_v<std::remove_reference_t<decltype(({0}))>> ? 1 : 2)")
def tmpl_ab(x: AB) -> int32: ...


@cpp_template("(std::is_const_v<std::remove_reference_t<decltype(({0}))>> ? 1 : 2)")
def tmpl_ba(x: BA) -> int32: ...


def body_ab(x: AB) -> int32:
    return tmpl_ab(x)


def body_ba(x: BA) -> int32:
    return tmpl_ba(x)


class Leaf:
    n: int32

    def __init__(self) -> None:
        self.n = 0

    @readonly
    def again(self) -> Own[Leaf]:
        return Leaf()


class Arg:
    n: int32

    def __init__(self) -> None:
        self.n = 0

    @readonly
    def a(self) -> Own[Leaf]:
        return Leaf()

    @readonly
    def b(self) -> Own[Leaf]:
        return Leaf()


def fwd_native_ab(x: AB) -> int32:
    return native_ab(x)  # tpyc: ok


def fwd_native_ba(x: BA) -> int32:
    return native_ba(x)  # tpyc: ok


def fwd_method_ab(x: AB) -> int32:
    p = Probe()
    return p.m(x)  # tpyc: ok


def fwd_method_ba(x: BA) -> int32:
    p = Probe()
    return p.m_ba(x)  # tpyc: ok


def fwd_tmpl_ab(x: AB) -> int32:
    return tmpl_ab(x)  # tpyc: ok


def fwd_tmpl_ba(x: BA) -> int32:
    return tmpl_ba(x)  # tpyc: ok


def fwd_body_ab(x: AB) -> int32:
    return body_ab(x)  # tpyc: ok


def fwd_body_ba(x: BA) -> int32:
    return body_ba(x)  # tpyc: ok


def main() -> None:
    x = Arg()
    # each spelling of the callee, both member orders
    print("native:", fwd_native_ab(x), fwd_native_ba(x))
    print("method:", fwd_method_ab(x), fwd_method_ba(x))
    print("template:", fwd_tmpl_ab(x), fwd_tmpl_ba(x))
    print("bodied:", fwd_body_ab(x), fwd_body_ba(x))
    shapes_main()


main()
