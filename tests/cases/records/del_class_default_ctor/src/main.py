# A class with its own `__del__` is built without arguments whatever its
# fields hold: each shape written out, then as a generic class.
from __future__ import annotations
from tpy import int32, make_default, nocopy


class Res:
    k: int32

    def __init__(self, k: int32) -> None:
        self.k = k

    def __del__(self) -> None:
        print("  res", self.k)


@nocopy
class Item:
    k: int32

    def __init__(self, k: int32) -> None:
        self.k = k


class Bag[T]:
    items: list[T]

    def __init__(self) -> None:
        self.items = []


class InList:
    xs: list[Res]

    def __init__(self) -> None:
        self.xs = []

    def __del__(self) -> None:
        print("  del", len(self.xs))


class InListG[T]:
    xs: list[T]

    def __init__(self) -> None:
        self.xs = []

    def __del__(self) -> None:
        print("  del", len(self.xs))


class InDict:
    d: dict[int32, Res]

    def __init__(self) -> None:
        self.d = {}

    def __del__(self) -> None:
        print("  del", len(self.d))


class InDictG[T]:
    d: dict[int32, T]

    def __init__(self) -> None:
        self.d = {}

    def __del__(self) -> None:
        print("  del", len(self.d))


class InOptional:
    r: Res | None

    def __init__(self) -> None:
        self.r = None

    def __del__(self) -> None:
        print("  del", self.r is not None)


class InOptionalG[T]:
    r: T | None

    def __init__(self) -> None:
        self.r = None

    def __del__(self) -> None:
        print("  del", self.r is not None)


class InBag:
    bag: Bag[Res]

    def __init__(self) -> None:
        self.bag = Bag[Res]()

    def __del__(self) -> None:
        print("  del", len(self.bag.items))


class InBagG[T]:
    bag: Bag[T]

    def __init__(self) -> None:
        self.bag = Bag[T]()

    def __del__(self) -> None:
        print("  del", len(self.bag.items))


class Node:
    kids: list[Node]

    def __init__(self) -> None:
        self.kids = []

    def __del__(self) -> None:
        print("  del", len(self.kids))


class NodeG[T]:
    kids: list[NodeG[T]]

    def __init__(self) -> None:
        self.kids = []

    def __del__(self) -> None:
        print("  del", len(self.kids))


class Items:
    xs: list[Item]

    def __init__(self) -> None:
        self.xs = []

    def __del__(self) -> None:
        print("  del", len(self.xs))


# No `__init__`: the compiler makes the constructor.
class Bare:
    xs: list[Item]

    def __del__(self) -> None:
        print("  del bare")


class BareG[T]:
    xs: list[T]

    def __del__(self) -> None:
        print("  del bare")


def in_list() -> None:
    print("list")
    a = make_default[InList]()  # tpyc: ok
    a.xs.append(Res(1))


def in_list_generic() -> None:
    print("list generic")
    a = make_default[InListG[Res]]()  # tpyc: ok
    a.xs.append(Res(2))


def in_dict() -> None:
    print("dict")
    a = make_default[InDict]()  # tpyc: ok
    a.d[0] = Res(3)


def in_dict_generic() -> None:
    print("dict generic")
    a = make_default[InDictG[Res]]()  # tpyc: ok
    a.d[0] = Res(4)


def in_optional() -> None:
    print("optional")
    a = make_default[InOptional]()  # tpyc: ok
    a.r = Res(5)


def in_optional_generic() -> None:
    print("optional generic")
    a = make_default[InOptionalG[Res]]()  # tpyc: ok
    a.r = Res(6)


def in_bag() -> None:
    print("user container")
    a = make_default[InBag]()  # tpyc: ok
    a.bag.items.append(Res(7))


def in_bag_generic() -> None:
    print("user container generic")
    a = make_default[InBagG[Res]]()  # tpyc: ok
    a.bag.items.append(Res(8))


def recursive() -> None:
    print("recursive")
    a = make_default[Node]()  # tpyc: ok
    a.kids.append(Node())


def recursive_generic() -> None:
    print("recursive generic")
    a = make_default[NodeG[int32]]()  # tpyc: ok
    a.kids.append(NodeG[int32]())


def nocopy_items() -> None:
    print("nocopy items")
    a = make_default[Items]()  # tpyc: ok
    a.xs.append(Item(9))


def nocopy_items_generic() -> None:
    print("nocopy items generic")
    a = make_default[InListG[Item]]()  # tpyc: ok
    a.xs.append(Item(10))


def no_init() -> None:
    print("no init")
    a = Bare()  # tpyc: ok


def no_init_generic() -> None:
    print("no init generic")
    a = BareG[Item]()  # tpyc: ok


def main() -> None:
    in_list()
    in_list_generic()
    in_dict()
    in_dict_generic()
    in_optional()
    in_optional_generic()
    in_bag()
    in_bag_generic()
    recursive()
    recursive_generic()
    nocopy_items()
    nocopy_items_generic()
    no_init()
    no_init_generic()


main()
