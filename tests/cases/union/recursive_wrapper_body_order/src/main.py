# A non-generic recursive-union wrapper is complete before the inline bodies
# that need it, and after the deduced bodies a constraint it spells needs.
from __future__ import annotations

from typing import Iterable, Iterator

from tpy import Own, int32

import part_aliases
import part_rebind


class Lit:
    v: int32

    def __init__(self, v: int32) -> None:
        self.v = v


class Add:
    children: list[Expr]

    # constructor: the member initializer destroys a list of the wrapper
    def __init__(self) -> None:
        self.children = []  # tpyc: ok

    # method returning the wrapper by reference
    def first(self) -> Expr:
        return self.children[0]  # tpyc: ok

    # method returning the wrapper by value
    def make(self, v: int32) -> Own[Expr]:
        return Lit(v)  # tpyc: ok

    class Cursor:
        # nested class: its method bodies take the same placement
        def make(self, v: int32) -> Own[Expr]:
            return Lit(v)  # tpyc: ok

    # method reading an alternative of a wrapper parameter
    def take(self, e: Expr) -> int32:
        if isinstance(e, Lit):  # tpyc: ok
            return e.v
        return -1


type Expr = Lit | Add


class Summer:
    # typed body iterating a class declared later: its deduced `__iter__`
    # is defined first
    def total(self, s: Stream) -> int32:
        n = 0
        for x in s:  # tpyc: ok
            n += x
        return n


class Stream:
    items: list[int32]

    def __init__(self) -> None:
        self.items = [1, 2]

    # deduced return: the constraint `Checked[Stream]` below needs it defined
    def __iter__(self) -> Iterator[int32]:
        return iter(self.items)


class Checked[T: Iterable[int32]]:
    def __init__(self, n: int32) -> None:
        self.n = n


# a wrapper whose member spells a constrained instantiation
type Pick = Checked[Stream] | list[Pick]


def main() -> None:
    a = Add()
    a.children = [Lit(3), Lit(4)]
    print("ctor:", len(a.children))
    e = a.first()
    print("method:", a.take(e))
    if isinstance(e, Lit):
        e.v = 30  # the borrowed wrapper aliases the element
    again = a.first()
    print("borrow:", a.take(again))
    m = a.make(6)
    print("by value:", a.take(m))
    n = Add.Cursor().make(8)
    print("nested:", a.take(n))
    p: Pick = Checked[Stream](5)
    print("bound:", isinstance(p, Checked))
    total = 0
    for x in Stream():
        total += x
    print("deduced:", total)
    print("later class:", Summer().total(Stream()))
    part_aliases.main()
    part_rebind.main()


main()
