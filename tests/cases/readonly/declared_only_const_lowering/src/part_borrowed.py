# A borrowed result passed to a parameter its generator writes binds the
# object it names, never a held copy; operator operands bind as call arguments.
from typing import Iterator
from tpy import int32, nocopy


class Item:
    n: int32

    def __init__(self, x: int32) -> None:
        self.n = x


@nocopy
class Acc:
    base: int32

    def __init__(self, base: int32) -> None:
        self.base = base


shared = Item(70)
shared_acc = Acc(10)


class Bag:
    def __init__(self, x: int32) -> None:
        self.n = x

    def __getitem__(self, i: int32) -> Item:
        return shared


class AccBag:
    def __init__(self, x: int32) -> None:
        self.n = x

    def __getitem__(self, i: int32) -> Acc:
        return shared_acc


def touch(p: Item) -> None:
    p.n += 0


def gen_item(p: Item) -> Iterator[int32]:
    touch(p)
    yield p.n
    yield p.n


def gen_acc(a: Acc) -> Iterator[int32]:
    a.base += 0
    yield a.base
    yield a.base


class A:
    def __init__(self, n: int32) -> None:
        self.n = n


class B:
    def __init__(self, n: int32) -> None:
        self.n = n

    def __ror__(self, other: A) -> int32:
        return self.n + other.n


def operands(a: A, b: B) -> None:
    print("borrowed ops", a | b, A(3) | b, a | B(4), A(3) | B(4))  # tpyc: ok


def main() -> None:
    for y in gen_item(Bag(3)[0]):  # the borrowed result is the object itself  # tpyc: ok
        print("borrowed item", y)
        shared.n += 1
    for z in gen_acc(AccBag(1)[0]):  # tpyc: ok
        print("borrowed nocopy", z)
        shared_acc.base += 1
    operands(A(1), B(2))
