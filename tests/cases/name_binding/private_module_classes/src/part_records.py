# A dataclass finds its base, and whether that is a dataclass, by the class
# the base is, not by its name.
from dataclasses import dataclass
from functools import total_ordering
from pkg import Renamed, _a, _b
from pkg._a import Named
from pkg._b import Fixed, Rec
from tpy import int32


# A dataclass named like the base it reaches through its module.
@dataclass
class Plain(_a.Plain):
    q: int32 = 3


# A base the package re-exports under another name.
@dataclass
class OverRenamed(Renamed):
    d: int32 = 5


# An ordinary base named like a dataclass gives no fields.
@dataclass
class OverPlain(_b.Plain):  # tpyc: warning(/does not call 'Plain.__init__'/)
    r: int32 = 4


# A base whose base has its name.
@dataclass
class Last(Rec):
    c: int32 = 3


# The dataclass base comes after a protocol.
@dataclass
class Second(Named, _a.Plain):
    s: int32 = 6

    def name_a(self) -> str:
        return "second"


# A dataclass inside a class, reached through its module.
@dataclass
class PartA(_a.Outer.Part):
    x: int32 = 7


@dataclass
class PartB(_b.Outer.Part):
    x: int32 = 7


# The ordering is completed from the `__eq__` and `__lt__` the base gives.
@total_ordering
class Rank(_a.Rank):
    pass


def main() -> None:
    rec = Rec(5)
    print("same-named base", rec, rec == Rec(5, 2), rec == Rec(6, 2))
    print("dotted base", Plain(7), Plain(7, 8).q)
    print("renamed base", OverRenamed(1), OverRenamed().d)
    print("ordinary base", OverPlain(9))
    print("chain", Last(1, 1), Last().a)
    print("second base", Second(8), Second(s=5), Second().name_a())
    # A frozen base of the same name, itself frozen.
    print("frozen base", Fixed(3), Fixed(3) == Fixed(3, 2))
    print("nested base", PartA(5), PartB(6))
    print("ordering", Rank(2) >= Rank(1), Rank(1) > Rank(2))
