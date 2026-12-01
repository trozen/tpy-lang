# A class's declared protocols are checked once the module's records are
# solved: a requirement may name a trait, or the implementation a class
# defined later.
from typing import Protocol

from tpy import Copyable


class Item:
    x: int

    def __init__(self, x: int) -> None:
        self.x = x


class Factory(Protocol):
    def make(self, item: Item) -> Copyable: ...


# Returning Item where the protocol asks for Copyable reads Item's nocopy.
class Maker(Factory):  # tpyc: ok
    def make(self, item: Item) -> Item:
        return item


class HasCount(Protocol):
    count: int


class Counter(Protocol):
    def make(self, x: "Counted") -> HasCount: ...


# Counted, defined later, gets the field HasCount requires from its __init__.
class CountMaker(Counter):  # tpyc: ok
    def make(self, x: "Counted") -> "Counted":
        return x


class Root:
    pass


class Base:
    def __init__(self, n: int) -> None:
        self.n = n


class Factory2(Protocol):
    def take(self, x: Base) -> "Child": ...


# A requirement naming a subclass defined later, met by a method returning
# the base: accepted in both orders (BUGS.md#protocol-member-relation-unsound-arms).
class BaseMaker(Factory2):  # tpyc: ok
    def take(self, x: Base) -> Base:
        return x


class Child(Base):
    pass


class Counted(Root):
    def __init__(self, count: int) -> None:
        self.count = count


def main() -> None:
    src = Item(5)
    got = Maker().make(src)
    got.x = 6  # the object returned is the one passed in
    print("deferred:", src.x, got.x)
    c = Counted(1)
    d = CountMaker().make(c)
    d.count = 2
    print("forward:", c.count, d.count)
    b = Base(1)
    t = BaseMaker().take(b)
    t.n = 2  # the object returned is the one passed in
    print("forward base:", b.n, t.n)
