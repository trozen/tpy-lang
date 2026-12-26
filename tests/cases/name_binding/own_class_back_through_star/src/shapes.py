from enum import Enum

from tools import *


# A signature.
def grow(c: "Circle") -> int:  # tpyc: ok
    c.r += 1
    return square(c.r)


# A return annotation and an enum.
def next_kind(k: "Kind") -> "Kind":  # tpyc: ok
    return Kind.BIG if k == Kind.SMALL else k


# An alias.
def half(n: "Size") -> int:  # tpyc: ok
    return n // 2


# A `type` body.
type MaybeCircle = Circle | None  # tpyc: ok


def radius(c: "MaybeCircle") -> int:
    return -1 if c is None else c.r


# A field and a method's parameter.
class Group:
    members: "list[Circle]"  # tpyc: ok

    def __init__(self) -> None:
        self.members = []

    def shrink(self, c: "Circle") -> None:  # tpyc: ok
        c.r -= 1


class Circle:
    r: int

    def __init__(self) -> None:
        self.r = 2


class Kind(Enum):
    SMALL = 1
    BIG = 2


type Size = int


# A body and a signature below the definition.
def fresh(c: "Circle") -> None:
    other: Circle = Circle()
    c.r += other.r


def demo() -> None:
    c = Circle()
    print("signature", grow(c), c.r)
    print("enum", next_kind(Kind.SMALL).value)
    print("alias", half(9))
    print("type body", radius(c), radius(None))
    group = Group()
    group.shrink(c)
    group.members.append(Circle())
    for held in group.members:
        held.r += 3
    print("class", len(group.members), c.r, group.members[0].r)
    fresh(c)
    print("below", c.r)
