# Membership through a binding `__contains__`, every spelling, renders the
# member it binds; a binding taking the needle over (`Own[Node]`, any
# spelling, generic too) receives it as the explicit `b.__contains__(n)`
# call does: the caller's copy. A binding with a C++ lookup of its own
# (a free function, a renamed member) compares the needle as written; one
# without receives it as the call's argument (converted, borrowed). Either
# way what it writes of the needle is the call's (`needle_writes`). A field's
# narrowing survives a named, `function=True` or templated `__contains__` and
# a builtin's; an undecorated or bare `@native` one ends it, `@pure` or not.
__tpy__ = {"includes": ["native_types.hpp"]}
from typing import Protocol
from tpy import Own, int32, int64, pure, readonly
from tpy.extern import native, cpp_template
from part_own import Node


@native
class Bag:
    def __init__(self) -> None: ...

    def __contains__(self, x: int32) -> bool: ...


@native
class BareBag:
    def __init__(self) -> None: ...

    @native
    @pure
    def __contains__(self, x: int32) -> bool: ...


@native
class NamedBag:
    def __init__(self) -> None: ...

    @native("has")
    def __contains__(self, x: int32) -> bool: ...


@native
class TmplBag:
    def __init__(self) -> None: ...

    @cpp_template("{self}.has({0})")
    def __contains__(self, x: int32) -> bool: ...


@native
class OwnBag:
    def __init__(self) -> None: ...

    def __contains__(self, n: Own[Node]) -> bool: ...


@native
class OwnFreeBag:
    def __init__(self) -> None: ...

    @native("own_bag_has", function=True)
    def __contains__(self, n: Own[Node]) -> bool: ...


@native
class OwnGenBag[T]:
    def __init__(self) -> None: ...

    @native("has")
    def __contains__(self, n: Own[T]) -> bool: ...


@native
class OptBag:
    def __init__(self) -> None: ...

    def __contains__(self, n: readonly[Node] | None) -> bool: ...


@native
class WideBag:
    def __init__(self) -> None: ...

    def __contains__(self, v: int64) -> bool: ...


@native
class OwnTmplBag:
    def __init__(self) -> None: ...

    @cpp_template("own_tmpl_has({self}, {0})")
    def __contains__(self, n: Own[Node]) -> bool: ...


@native
class MutBag:
    def __init__(self) -> None: ...

    @readonly(False)
    @native("mut_has", function=True)
    def __contains__(self, n: Node) -> bool: ...


class Bumpable(Protocol):
    def bump(self) -> None: ...


class Ticker:
    n: int32

    def __init__(self) -> None:
        self.n = 0

    def bump(self) -> None:
        self.n += 1


@native
class BumpBag:
    def __init__(self) -> None: ...

    @native("has_bumped")
    def __contains__(self, b: Bumpable) -> bool: ...


@native
class RoBag:
    def __init__(self) -> None: ...

    @readonly
    @native("ro_has")
    def __contains__(self, n: Node) -> bool: ...


class RoTwin:
    @readonly
    def __contains__(self, n: Node) -> bool:
        return n.v == 3


@native
class UnnamedFreeBag:
    def __init__(self) -> None: ...

    @native(function=True)
    def __contains__(self, x: int32) -> bool: ...


def own_spellings() -> None:
    # a free-function and a generic renamed binding taking the needle over:
    # the caller's copy, as for the explicit call
    fb = OwnFreeBag()
    n1 = Node(3)
    print("contains: own free", n1 in fb, n1.v)  # tpyc: warning(/copies Node into owned storage/)
    n2 = Node(3)
    print("contains: own free call", fb.__contains__(n2), n2.v)  # tpyc: warning(/copies Node into owned storage/)
    gb = OwnGenBag[Node]()
    n3 = Node(3)
    print("contains: own generic", n3 in gb, n3.v)  # tpyc: warning(/copies Node into owned storage/)
    tb = OwnTmplBag()
    n4 = Node(3)
    print("contains: own template", n4 in tb, n4.v)  # tpyc: warning(/copies Node into owned storage/)


def needle_forms() -> None:
    # the needle as the call's argument: borrowed into an Optional, widened
    n = Node(3)
    print("contains: optional", n in OptBag(), None in OptBag())  # tpyc: ok
    k = 3
    print("contains: widened", k in WideBag(), 4 in WideBag())  # tpyc: ok
    # an unnamed free-function lookup: its own name, the needle as written
    print("contains: unnamed free", 3 in UnnamedFreeBag())  # tpyc: ok


def mut_in(n: Node, b: MutBag) -> bool:
    # a binding's own lookup writing its needle: `n` stays mutable, as at
    # the explicit call
    return n in b  # tpyc: ok


def mut_call(n: Node, b: MutBag) -> bool:
    return b.__contains__(n)  # tpyc: ok


def bump_in(t: Ticker, b: BumpBag) -> bool:
    # through a protocol needle the argument's members answer: `t` stays
    # mutable
    return t in b  # tpyc: ok


def ro_in(n: Node, b: RoBag) -> bool:
    # `@readonly` covers the needle: `n` is const, as for the TPy twin
    return n in b  # tpyc: ok


def ro_twin_in(n: Node, b: RoTwin) -> bool:
    return n in b  # tpyc: ok


def needle_writes() -> None:
    n1 = Node(1)
    n2 = Node(2)
    print("contains: needle write", mut_in(n1, MutBag()), n1.v,
          mut_call(n2, MutBag()), n2.v)
    t = Ticker()
    print("contains: protocol needle", bump_in(t, BumpBag()), t.n)
    n3 = Node(3)
    print("contains: readonly", ro_in(n3, RoBag()), ro_twin_in(n3, RoTwin()))


class Slot:
    n: int32 | None

    def __init__(self) -> None:
        self.n = 5


def main() -> None:
    # undecorated / bare @native / renamed / template: the member each binds
    b1 = Bag()
    b2 = BareBag()
    b3 = NamedBag()
    b4 = TmplBag()
    print("contains:", 1 in b1, 2 in b2, 1 in b3, 3 in b4)  # tpyc: ok
    n = Node(3)
    ob = OwnBag()
    # the needle is the caller's copy, moved in: `n` keeps its value
    print("contains: own", n in ob, n.v)  # tpyc: warning(/copies Node into owned storage/)
    s = Slot()
    xs = [1, 2]
    if s.n is not None:
        # a `@pure` binding and a builtin container keep the narrowing
        if 1 in b2 and 1 in xs:
            print("contains: narrowed", s.n + 1)
    own_spellings()
    needle_forms()
    needle_writes()
