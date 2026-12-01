# Send / Sync markers substituted at a class of this module defined before
# (`Early`) or after (`Late`) the class that uses it: through a generic base,
# a field, a restated base, a generic alias. Each pair answers alike.
from __future__ import annotations

from tpy import Own, Send, Sync, int32


class Base[T]:
    x: Send[T]

    def __init__(self, x: Own[Send[T]]) -> None:
        self.x = x


class SyncBase[T]:
    x: Sync[T]

    def __init__(self, x: Own[Sync[T]]) -> None:
        self.x = x


class Getter[T]:
    def get(self) -> int32:
        return 1


class Mid[U](Getter[Send[U]]):
    pass


type Tree[T] = Send[T] | list[Tree[T]]


class Early:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


# Inherited constructors whose parameter is `Send[T]` / `Sync[T]`.
class SubE(Base[Early]):
    pass


class SubL(Base["Late"]):
    pass


class SyncSubE(SyncBase[Early]):
    pass


class SyncSubL(SyncBase["Late"]):
    pass


# The same at a container of the class.
class ListSubE(Base[list[Early]]):
    pass


class ListSubL(Base[list["Late"]]):
    pass


# A field of a generic class holding `Send[T]`, instantiated at the class.
class HolderE:
    b: Base[Early]

    def __init__(self) -> None:
        self.b = Base(Early(4))


class HolderL:
    b: Base[Late]

    def __init__(self) -> None:
        self.b = Base(Late(5))


# The base `Getter[Send[U]]` restated at the class: a `Getter` of it.
class Sub2E(Mid[Early]):
    pass


class Sub2L(Mid["Late"]):
    pass


def take_early(g: Getter[Early]) -> int32:
    return g.get()


def take_late(g: Getter[Late]) -> int32:
    return g.get()


# A generic recursive alias over `Send[T]` used at the class.
class AliasE:
    t: Tree[Early]

    def __init__(self) -> None:
        self.t = Early(6)


class AliasL:
    t: Tree[Late]

    def __init__(self) -> None:
        self.t = Late(7)


class Late:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


def main() -> None:
    e = SubE(Early(1))  # tpyc: ok
    late = SubL(Late(2))  # tpyc: ok
    e.x.n += 10  # the object passed in is the one held
    print("markers sub:", e.x.n, late.x.n)
    print("markers sync:", SyncSubE(Early(3)).x.n, SyncSubL(Late(3)).x.n)
    es = ListSubE([Early(8)])  # tpyc: ok
    ls = ListSubL([Late(9)])  # tpyc: ok
    print("markers list:", es.x[0].n, ls.x[0].n)
    print("markers field:", HolderE().b.x.n, HolderL().b.x.n)
    print("markers mro:", take_early(Sub2E()), take_late(Sub2L()))  # tpyc: ok
    AliasE()
    AliasL()
    print("markers alias: ok")
