# Aliases a wrapper names: each alias is resolved after the aliases its body
# names, so the wrapper is the same whatever order the aliases are declared in.
from __future__ import annotations

from typing import Callable, Protocol

from tpy import Own, int32

from part_item import Item as Foreign


# a wrapper naming plain aliases declared after it, one sorting before its
# name and one after
type Tree = int32 | list[Aa] | list[Zz] | list[Tree]
type Aa = int32
type Zz = str

# through a second alias declared after it
type Deep = int32 | list[Middle] | list[Deep]
type Middle = list[Late]
type Late = int32

# a generic wrapper naming an alias declared after it
type GT[T] = T | list[Gx] | list[GT[T]]
type Gx = int32

# the same aliases declared before the wrapper
type Ab = int32
type Zb = str
type Before = int32 | list[Ab] | list[Zb] | list[Before]

# a wrapper embedding a wrapper declared after it
type Outer = int32 | Inner | list[Outer]
type Inner = str | list[Inner]

# a callable alias naming an alias declared after it
type Pick = Callable[[Arg], int32]
type Arg = int32

# a generic alias's own parameter is not the module alias of that name
type T = list[G[int32]]
type G[T] = T | str

# an imported class keeps its meaning beside a local alias of its short name,
# declared before or after the alias that names the import
type Trigger = list[Item]
type View = Foreign
type Item = str
type Shadowed = Foreign


class HasSize(Protocol):
    def size(self) -> int32: ...


class Checked[T: HasSize]:
    n: int32

    def __init__(self) -> None:
        self.n = 0


class Holder[T]:
    v: T

    def __init__(self, v: Own[T]) -> None:
        self.v = v

    def size(self) -> int32:
        return 1


# a plain alias whose constraint needs the wrapper complete
type Wrapped = Checked[Holder[Tree]]

def count(t: Tree) -> int32:
    return 1


def deep(t: Deep) -> int32:
    return 2


def generic(t: GT[int32]) -> int32:
    return 3


def before(t: Before) -> int32:
    return 5


def outer(t: Outer) -> int32:
    if isinstance(t, str):
        return 4
    return 0


def double(x: int32) -> int32:
    return x * 2


def call(f: Pick, x: Arg) -> int32:
    return f(x)


def size(t: T) -> int32:
    return len(t)


def take(x: View) -> int32:
    return x.n


def take_late(x: Shadowed) -> int32:
    return x.n


def main() -> None:
    names: list[Zz] = ["a", "b"]
    print("alias:", count(names))  # tpyc: ok
    print("alias chain:", deep(7))  # tpyc: ok
    print("alias generic:", generic(7))  # tpyc: ok
    print("alias wrapper:", outer("x"))  # tpyc: ok
    inner: list[Inner] = ["y"]
    print("alias wrapper list:", outer(inner))  # tpyc: ok
    later: list[Zb] = ["c"]
    print("alias before:", before(later))  # tpyc: ok
    print("alias callable:", call(double, 6))  # tpyc: ok
    print("alias param:", size([1, "z"]))  # tpyc: ok
    print("alias import:", take(Foreign(43)), take_late(Foreign(44)))  # tpyc: ok
    w = Checked[Holder[Tree]]()
    print("alias constraint:", w.n)  # tpyc: ok
