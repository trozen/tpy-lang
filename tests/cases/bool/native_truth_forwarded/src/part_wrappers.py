# The renamed truth dunder seen through what wraps the value: an Optional, a
# union, a pointer, a TPy subclass, a list element at map(bool), and an
# Any; all / any / filter(None) answer by the C++ type
# (BUGS.md#native-truth-erased-in-generics).
from typing import Any
from tpy import int32, Ptr, copy, take_ptr
from fixtures import Bag, Flag, SubBag, full_bag


def opt(o: Bag | None) -> None:
    # an Optional of the binding: engaged AND its own truth
    print("optional:", bool(o), "if" if o else "else", not o)  # tpyc: ok


def union(u: Flag | int32) -> None:
    # a union's active member
    print("union:", bool(u))  # tpyc: ok


def ptr(p: Ptr[Bag]) -> None:
    # a pointer: non-null AND its pointee's truth
    print("ptr:", bool(p), "if" if p else "else")  # tpyc: ok


class OtherSub(Bag):
    # a subclass in another module than the binding
    pass


def sub(s: SubBag, t: OtherSub) -> None:
    # a TPy class deriving the binding inherits its __len__
    print("subclass:", bool(s), "if" if s else "else", bool(t), not t)  # tpyc: ok


def elements(bags: list[Bag], flags: list[Flag]) -> None:
    # each element's truth at the runtime positions
    n = 0
    for _ in filter(None, bags):
        n += 1
    print("filter(None):", n)  # tpyc: ok
    print("any / all:", any(bags), all(bags), any(flags), all(flags))  # tpyc: ok


def boxed(b: Bag, g: Flag) -> None:
    # an Any boxing the binding where its TPy type is known
    a: Any = copy(b)
    h: Any = copy(g)
    print("Any:", bool(a), "if" if h else "else")  # tpyc: ok


def main() -> None:
    empty = Bag()
    full = full_bag()
    opt(empty)
    opt(full)
    opt(None)
    off = Flag(False)
    on = Flag(True)
    union(off)
    union(on)
    zero = 0
    union(zero)
    ptr(take_ptr(empty))
    ptr(take_ptr(full))
    ptr(None)
    sub(SubBag(), OtherSub())
    bags: list[Bag] = []
    bags.append(Bag())
    bags.append(full_bag())
    flags = [Flag(False), Flag(True)]
    elements(bags, flags)
    print("map(bool):", list(map(bool, flags)))  # tpyc: ok
    boxed(empty, off)
