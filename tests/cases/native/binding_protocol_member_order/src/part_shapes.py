# Member order at other protocol shapes, through a @cpp_template that
# reports whether its argument is const (1) or mutable (2): a protocol whose
# member returns the protocol itself, a diamond (two members reaching one
# protocol) and a binding over `Iterable` (whose iterator's `__iter__`
# returns the iterator) all read mutable (2 2), in both member orders where
# there are two: the parameter does not declare readonly.
from typing import Iterable, Protocol
from tpy import Own, int32, readonly
from tpy.extern import cpp_template


class CycAB(Protocol):
    @readonly
    def a(self) -> "CycAB": ...
    @readonly
    def b(self) -> int32: ...


class CycBA(Protocol):
    @readonly
    def b(self) -> int32: ...
    @readonly
    def a(self) -> "CycBA": ...


@cpp_template("(std::is_const_v<std::remove_reference_t<decltype(({0}))>> ? 1 : 2)")
def cyc_ab(x: CycAB) -> int32: ...


@cpp_template("(std::is_const_v<std::remove_reference_t<decltype(({0}))>> ? 1 : 2)")
def cyc_ba(x: CycBA) -> int32: ...


class Cyc:
    n: int32

    def __init__(self) -> None:
        self.n = 0

    @readonly
    def a(self) -> Own[Cyc]:
        return Cyc()

    @readonly
    def b(self) -> int32:
        return 1


def fwd_cyc_ab(x: CycAB) -> int32:
    return cyc_ab(x)  # tpyc: ok


def fwd_cyc_ba(x: CycBA) -> int32:
    return cyc_ba(x)  # tpyc: ok


class D(Protocol):
    @readonly
    def n(self) -> int32: ...


class L(Protocol):
    @readonly
    def x(self) -> D: ...


class R(Protocol):
    @readonly
    def x(self) -> D: ...


class DiaAB(Protocol):
    @readonly
    def a(self) -> L: ...
    @readonly
    def b(self) -> R: ...


class DiaBA(Protocol):
    @readonly
    def b(self) -> R: ...
    @readonly
    def a(self) -> L: ...


@cpp_template("(std::is_const_v<std::remove_reference_t<decltype(({0}))>> ? 1 : 2)")
def dia_ab(x: DiaAB) -> int32: ...


@cpp_template("(std::is_const_v<std::remove_reference_t<decltype(({0}))>> ? 1 : 2)")
def dia_ba(x: DiaBA) -> int32: ...


class DLeaf:
    k: int32

    def __init__(self) -> None:
        self.k = 0

    @readonly
    def n(self) -> int32:
        return 1


class Mid:
    k: int32

    def __init__(self) -> None:
        self.k = 0

    @readonly
    def x(self) -> Own[DLeaf]:
        return DLeaf()


class Top:
    k: int32

    def __init__(self) -> None:
        self.k = 0

    @readonly
    def a(self) -> Own[Mid]:
        return Mid()

    @readonly
    def b(self) -> Own[Mid]:
        return Mid()


def fwd_dia_ab(x: DiaAB) -> int32:
    return dia_ab(x)  # tpyc: ok


def fwd_dia_ba(x: DiaBA) -> int32:
    return dia_ba(x)  # tpyc: ok


@cpp_template("(std::is_const_v<std::remove_reference_t<decltype(({0}))>> ? 1 : 2)")
def iter_reader(it: Iterable[int32]) -> int32: ...


def fwd_iterable(xs: list[int32]) -> int32:
    return iter_reader(xs)  # tpyc: ok


def append_zero(xs: list[int32]) -> int32:
    xs.append(0)
    return len(xs)


def observe(xs: list[int32]) -> None:
    for v in xs:
        # The reading forwarder leaves the list it is handed unwritten, so
        # the loop may pass it; a writing one is warned.
        fwd_iterable(xs)  # tpyc: ok
        n = append_zero(xs)  # tpyc: warning(/Passing borrowed container 'xs'/)
        print("iterable observed:", v, n)
        break


def main() -> None:
    # a protocol reaching itself at its own arguments
    print("cycle:", fwd_cyc_ab(Cyc()), fwd_cyc_ba(Cyc()))
    # a binding over Iterable
    print("iterable:", fwd_iterable([1, 2]))
    # a diamond
    print("diamond:", fwd_dia_ab(Top()), fwd_dia_ba(Top()))
    observe([5, 6])
