# Defaults and a `_` annotation of `dep` placed here, where `VAL` and `Num`
# name something else.
import asyncio
from dataclasses import dataclass
from typing import Final, Iterator

from tpy import int32
import dep
from dep import Limited, P
from cmac import (keep_inherited, paste_default, place, place_call_edited,
                  place_first_renamed, read_v_of)
from kmac import paste
from nmac import add_get, set_both, with_total

VAL: Final[int32] = 100
OTHER: Final[int32] = 50
type Num = int32
SET: list[int32] = []


@place(source="P")
class Plain:
    x: int32


# dep's enum, which nothing here names.
@dataclass
@place(source="ByEnumMethod")
class FromEnumMethod:
    made: dep.Item


@dataclass
@place(source="Stacked")
class FromStacked:
    x: int32


@dataclass
@place(source="Deferred")
class FromDeferred:
    x: int32


# `tpy.int32(VAL)` with another argument: `tpy`, which this module does not
# bind, is still dep's.
@place_call_edited(source="Dotted")
class FromDotted:
    x: int32


# A default also placed in a method of `dep`, and one `@dataclass` took out of
# `field(default=VAL)`: each is dep's still.
@place(source="InMethod")
class FromInMethod:
    x: int32


@place(source="Wrapped")
class FromWrapped:
    x: int32


@place(source="Cleared")
class FromCleared:
    x: int32


# The edited name is this module's, the other one dep's.
@dataclass
@place_first_renamed(source="Names")
class FromNames:
    both: dep.Pair


# The factory is dep's `Item`.
@dataclass
class Item:
    v: int32 = VAL


@dataclass
@place(source="Maker")
class FromMaker:
    made: dep.Item


@keep_inherited
class HereLimited(Limited):
    pass


# The parent's `Limits.TOP` placed in a body, where the next macro makes it
# the parameter's `item.v`.
@read_v_of(name="item")
@paste_default(source="HereLimited")
def edited(item: Item) -> int32:
    return 0


# The parent's default, set back on it and on a field of this class.
@set_both
class Both(P):
    y: int32


# One cached method, its default read in each module; one cached nested def.
@add_get
class Getter:
    pass


@with_total
def summed(xs: list[tuple[int32, int32]]) -> int32:
    return 0


# `d: dict[Num, _] = {3000000000: 4}`: the key needs dep's `Num`, an int64.
@paste(of="typed")
def moved() -> int32:
    return d[3000000000]


class Holder:
    @paste(of="typed")
    def method(self) -> int32:
        return len(d)

    @property
    @paste(of="typed")
    def prop(self) -> int32:
        return len(d) + 1

    @prop.setter
    @paste(of="typed")
    def prop(self, value: int32) -> None:
        SET.append(value + d[3000000000])


@paste(of="typed")
def generated() -> Iterator[int32]:
    yield len(d)
    yield 9


@paste(of="typed")
async def coroutine() -> int32:
    await asyncio.sleep(0)
    return len(d) + 2


@paste(of="typed")
def nested() -> int32:
    def inner() -> int32:
        return len(d) + 3
    return inner()


def main() -> None:
    print("moved defaults", dep.Stacked().x, dep.Deferred().x)
    print("moved placed", Plain().x, FromStacked().x, FromDeferred().x,
          FromDotted().x)
    print("moved kept elsewhere", dep.InMethod.first(), FromInMethod().x, dep.Wrapped().x,
          FromWrapped().x, Both().x, Both().y)
    print("moved at home", FromCleared().x, FromNames().both.a, FromNames().both.b, dep.Shadow().y,
          dep.ShadowOwn().y, FromMaker().made.v, Item().v)
    print("moved enum method", FromEnumMethod().made.v, dep.ByEnumMethod().made.v)
    print("moved edited in a body", edited(Item(9)))
    print("moved cached defs", dep.Getter().get(), Getter().get(),
          dep.summed([(1, 2)]), summed([(1, 2), (3, 4)]))
    Holder().prop = 5
    print("moved setter", SET)
    print("moved annotation", moved(), Holder().method(), Holder().prop,
          list(generated()), asyncio.run(coroutine()), nested())
