# A parameter or local named like a type of the conversion's target hides
# that type in the C++ body: the target spells every leaf fully qualified.
from typing import Callable
from tpy import int32
from fixtures import Num


class Cell:
    def __init__(self, v: int32) -> None:
        self.v = v


class new_:
    def __init__(self, v: int32) -> None:
        self.v = v


def bump(u: Cell | int32) -> int32:
    if isinstance(u, Cell):
        u.v += 1
        return u.v
    return u


def free(xs: list[Cell | int32], Cell: int32) -> int32:
    return bump(xs[0]) + Cell  # storage element -> borrow, under a shadowing param


def local(xs: list[Cell | int32]) -> int32:
    Cell = 100
    return bump(xs[0]) + Cell  # the same under a shadowing local


class Box:
    n: int32

    def __init__(self, xs: list[Cell | int32], Cell: int32) -> None:
        self.n = bump(xs[0]) + Cell  # constructor

    def get(self, xs: list[Cell | int32], Cell: int32) -> int32:
        return bump(xs[0]) + Cell  # method


def nested(xs: list[Cell | int32]) -> int32:
    def inner(Cell: int32) -> int32:
        return bump(xs[0]) + Cell  # a nested def's param, in the body it emits into
    return inner(5)


def apply(f: Callable[[int32], int32]) -> int32:
    return f(7)


def peek(u: Cell | int32) -> int32:
    if isinstance(u, Cell):
        return u.v
    return u


def lam(xs: list[Cell | int32]) -> int32:
    # A lambda's param shadows the record. The capture is a warned copy; the
    # body only reads, since a write through a capture is
    # BUGS.md#lambda-write-through-capture-build-error.
    return apply(lambda Cell: peek(xs[0]) + Cell)  # tpyc: warning(/copies the object/)


def show_int(u: Cell | int32) -> int32:
    if isinstance(u, Cell):
        return u.v
    return u


def int_leaf(xs: list[Cell | int32], int32_t: int32) -> int32:
    # A param named like the C++ int32_t; the body spells no other type.
    return show_int(xs[0])


type Item = Cell | int32


def show_item(u: Item) -> int32:
    if isinstance(u, Cell):
        return u.v
    return u


def alias_param(xs: list[Item], u: Item, Item: int32) -> int32:
    # A param named like a union alias: the target spells the union itself,
    # never the alias the param hides -- whole, and inside a member.
    # A borrowed parameter appended: the copy is CPython's aliasing lost.
    xs.append(u)  # tpyc: warning(/copies/)
    return show_item(xs[1]) + Item


def show_nested(u: Cell | list[Num]) -> int32:
    if isinstance(u, Cell):
        return u.v
    return len(u)


def alias_member(ys: list[Cell | list[Num]], Num: int32) -> int32:
    return show_nested(ys[0]) + Num


type Tree = int32 | list[Tree]
type GTree[T] = T | list[GTree[T]]


def show_tree(u: Cell | list[Tree]) -> int32:
    if isinstance(u, Cell):
        return u.v
    return len(u)


def show_gtree(u: Cell | list[GTree[int32]]) -> int32:
    if isinstance(u, Cell):
        return u.v
    return len(u)


def rec_member(xs: list[Cell | list[Tree]], Tree: int32) -> int32:
    # A param named like a recursive alias: the target names its wrapper
    # struct qualified, plain and generic.
    return show_tree(xs[0]) + Tree


def grec_member(xs: list[Cell | list[GTree[int32]]], GTree: int32) -> int32:
    return show_gtree(xs[0]) + GTree


def show_new(u: new_ | int32) -> int32:
    if isinstance(u, new_):
        return u.v
    return u


def renamed(xs: list[new_ | int32], new: int32) -> int32:
    return show_new(xs[0]) + new  # `new` spells `new_` in C++, the record's name


def show_list(u: Cell | list[int32]) -> int32:
    if isinstance(u, Cell):
        return u.v
    return len(u)


def show_none(u: Cell | new_ | None) -> int32:
    if isinstance(u, Cell):
        return u.v
    return 0


std_ls: list[Cell | list[int32]] = [Cell(5)]
std_ns: list[Cell | new_ | None] = [Cell(6)]


def std_param[std](x: std) -> int32:
    # A type parameter named `std`: the target roots every standard type
    # at the global namespace (`::std::vector`, `::std::monostate`).
    return show_list(std_ls[0]) + show_none(std_ns[0])


def main() -> None:
    print("shadow_std", std_param(1))
    xs: list[Cell | int32] = [Cell(1)]
    print("shadow_free", free(xs, 10))
    print("shadow_local", local(xs))
    print("shadow_ctor", Box(xs, 30).n)
    print("shadow_method", Box(xs, 0).get(xs, 40))
    print("shadow_nested", nested(xs))
    print("shadow_lambda", lam(xs))
    print("shadow_int", int_leaf(xs, 1))
    print("shadow_alias", alias_param(xs, Cell(4), 2))
    ys: list[Cell | list[Num]] = [Cell(2)]
    print("shadow_alias_member", alias_member(ys, 3))
    ts: list[Cell | list[Tree]] = [Cell(2)]
    gs: list[Cell | list[GTree[int32]]] = [Cell(3)]
    print("shadow_recursive", rec_member(ts, 1), grec_member(gs, 1))
    ns: list[new_ | int32] = [new_(3)]
    print("shadow_new", renamed(ns, 1))
    # Every call wrote through the borrow into the list's element.
    c = xs[0]
    if isinstance(c, Cell):
        print("shadow_element", c.v)
