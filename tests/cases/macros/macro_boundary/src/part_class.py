# Field defaults a class macro edits, keeps, shares and flags.
from dataclasses import dataclass, field

from tpy import int32
from cmac import (copy_factory, edit, edit_deferred, edit_parts, flag_off, flag_on,
                  init_then_edit, keep_views, list_views, match_second, passes,
                  set_inherited_back, share_then_replace, to_methods)


# An edit of a default an `__init__` was built from changes the field, not
# that `__init__`; a subclass built later reads the field.
@edit
@dataclass
class Above:
    x: int32 = 17


@dataclass
class AboveSub(Above):
    y: int32 = 1


@dataclass
@edit_deferred
class Below:
    x: int32 = 17


@dataclass
class BelowSub(Below):
    y: int32 = 1


@dataclass
@init_then_edit
class OwnInit:
    x: int32 = 17


@dataclass
class OwnInitSub(OwnInit):
    y: int32 = 1


# Edits inside an f-string, a comprehension, and of one node placed twice.
@to_methods
@edit_parts
class Parts:
    text: str = f"v{7}"
    rows: list[int32] = [i * 2 for i in range(3)]
    pair: int32 = 1 + 2

    def __init__(self) -> None:
        self.text = ""
        self.rows = []


# An inherited default set back as it was is no change of the parent.
@set_inherited_back(how="direct")
@dataclass
class Direct(Above):
    z: int32 = 3


@set_inherited_back(how="refetched")
@dataclass
class Refetched(Above):
    z: int32 = 3


@set_inherited_back(how="cloned")
@dataclass
class Cloned(Above):
    z: int32 = 3


@dataclass
class Item:
    v: int32 = 1


@dataclass
class Maker:
    made: Item = field(default_factory=Item)


# A factory set with the flag left out stays one: the parent's, a sibling
# field's and a clone.
@dataclass
@copy_factory
class Copied(Maker):
    a: Item
    b: Item
    c: Item


@dataclass
class Base:
    n: int32 = 4


# The flag added to an untouched default, own and inherited, and taken off.
@dataclass
@flag_off
@flag_on
class Flagged(Base):
    own: int32 = 6
    inherited: int32


@dataclass
@share_then_replace
class Shared:
    a: int32
    b: int32


# The match names of the inner macro outlast the outer one.
@passes
@match_second
class Matched:
    a: int32
    b: int32

    def __init__(self, a: int32, b: int32) -> None:
        self.a = a
        self.b = b


@keep_views
class Viewed:
    first: int32 = 31
    second: int32 = 32


@list_views(source="Viewed")
class Viewer:
    pass


def main() -> None:
    print("class edit above init", Above().x, AboveSub().x)
    print("class edit deferred", Below().x, BelowSub().x)
    print("class own init", OwnInit().x, OwnInitSub().x)
    print("class parts", Parts.make_text(), Parts.make_rows(), Parts().pair)
    print("class inherited set back", Direct().x, Refetched().x, Cloned().x)
    one, two = Copied(), Copied()
    one.a.v = 5
    one.b.v = 6
    one.c.v = 7
    # Each field of each object is an item of its own.
    print("class factories", Copied.flags(), one.made.v, one.a.v, one.b.v, one.c.v,
          two.a.v, two.b.v, two.c.v)
    print("class flags", Flagged.flags(), Flagged().own, Flagged().inherited)
    print("class shared", Shared().a, Shared().b)
    match Matched(1, 2):
        case Matched(x):
            print("class match args", x)
    print("class views", Viewer.views(), Viewed().first)
