# A class with `__copy__` is copyable whatever it holds; a `Copyable` bound the
# method puts on a class parameter makes the copy ask it of the argument.
from __future__ import annotations
from tpy import Copyable, Own, copy, int32
from tplib.array_list import ArrayList
import part_protocols
from fixtures import N


class Bounded[T]:
    x: T
    k: int32

    def __init__(self, x: Own[T], k: int32) -> None:
        self.x = x
        self.k = k

    def __copy__[T: Copyable](self) -> Own[Bounded[T]]:
        return Bounded[T](copy(self.x), self.k)


class Unbounded[T]:
    k: int32

    def __init__(self, k: int32) -> None:
        self.k = k

    def __copy__(self) -> Own[Unbounded[T]]:
        return Unbounded[T](self.k)


def bounded() -> None:
    a = Bounded[int32](1, 2)
    b = copy(a)  # tpyc: ok
    b.k = 3
    print("bounded", a.k, b.k, b.x)


def bounded_moves() -> None:
    a = Bounded[N](N(1), 2)
    xs = [a]  # tpyc: ok
    xs[0].x.k = 4
    print("moves", xs[0].x.k)


def unbounded() -> None:
    a = Unbounded[N](1)
    b = copy(a)  # tpyc: ok
    b.k = 2
    print("unbounded", a.k, b.k)


def array_list() -> None:
    a: ArrayList[int32, 2] = ArrayList()
    a.append(1)
    b = copy(a)  # tpyc: ok
    b.append(2)
    c: ArrayList[N, 2] = ArrayList()
    c.append(N(5))
    xs: list[ArrayList[N, 2]] = []
    xs.append(c)  # tpyc: ok
    print("array_list", len(a), len(b), len(xs[0]))


class Stack[T](ArrayList[T, 4]):
    # `super().__copy__()` meets the inherited bound through this one.
    def dup[T: Copyable](self) -> Own[ArrayList[T, 4]]:
        return super().__copy__()  # tpyc: ok


def twice[T: Copyable](a: ArrayList[T, 2]) -> int32:
    b = a.__copy__()  # tpyc: ok
    b.clear()
    return len(a) - len(b)


def called_by_name() -> None:
    a: ArrayList[int32, 2] = ArrayList()
    a.append(1)
    s = Stack[int32]()
    s.append(1)
    t = s.dup()
    t.append(2)
    print("by name", twice(a), len(a), len(s), len(t))


def main() -> None:
    bounded()
    bounded_moves()
    unbounded()
    array_list()
    called_by_name()
    part_protocols.main()


main()
