# What macros keep here and place in other modules: defaults reading this
# module's `VAL`, and a statement over this module's `Num`.
from dataclasses import dataclass, field
from enum import Enum
import os.path
import random as m
from typing import Final

import tpy
from tpy import int32, int64
from tpy.extern import cpp_template
from cmac import clear, keep, keep_deferred, make_from, make_generic, make_pair, place
from kmac import template
from nmac import add_get, keep_wrapped, return_kept, with_total

VAL: Final[int32] = 7
OTHER: Final[int32] = 8
type Num = int64


@keep
class P:
    x: int32 = int32(VAL)


# The next macros of the class replace the default after it was kept.
@dataclass
@keep
class Stacked:
    x: int32 = int32(VAL)


@keep_deferred
class Deferred:
    x: int32 = int32(VAL)


@keep
class Dotted:
    x: int32 = tpy.int32(VAL)


@template
def typed() -> None:
    d: dict[Num, _] = {3000000000: 4}


@return_kept
@keep
class InMethod:
    x: int32 = VAL


@dataclass
@keep_wrapped
class Wrapped:
    x: int32 = field(default=VAL)


# Kept, then no default of any field.
@dataclass
@clear
@keep
class Cleared:
    x: int32 = VAL


@dataclass
class Pair:
    a: int32 = 0
    b: int32 = 0


@dataclass
@keep
@make_pair
class Names:
    both: Pair


@keep
class Own:
    TOP: Final[int32] = 7
    x: int32 = TOP


# The names kept above, where this class binds its own.
@place(source="P")
class Shadow:
    VAL: Final[int32] = 60
    y: int32 = 0


@place(source="Own")
class ShadowOwn:
    TOP: Final[int32] = 60
    y: int32 = 0


class Limits:
    TOP: Final[int32] = 7
    LOW: Final[int32] = 6


@keep
class Limited:
    x: int32 = Limits.TOP


@dataclass
class Item:
    v: int32 = VAL


@keep
@dataclass
class Maker:
    made: Item = field(default_factory=Item)


class Tone(Enum):
    RED = 1
    BLUE = 2

    @staticmethod
    def count() -> int32:
        return 2


@dataclass
class Shade:
    tone: Tone = Tone.RED


@keep
class Toned:
    x: Tone = Tone.RED


@keep
class Converted:
    x: int32 = tpy.int32(7)


# Factories calling a function, a static method and a module's function.
def make() -> int32:
    return 3


def other() -> int32:
    return 3


class Cfg:
    @staticmethod
    def size() -> int32:
        return 4

    @staticmethod
    def big() -> int32:
        return 6

    @staticmethod
    def same(n: int32) -> int32:
        return n


# The value is the size of the type argument.
@cpp_template("(static_cast<void>({0}), static_cast<int32_t>(sizeof({T})))")
def width[T](v: T) -> int32: ...


def grown[T](n: int32) -> int32:
    xs: list[T] = []
    return n + len(xs)


@dataclass
@keep
@make_from(source="Item(make())")
class ByFunction:
    made: Item


@dataclass
@keep
@make_from(source="Item(Cfg.size())")
class ByStatic:
    made: Item


@dataclass
@keep
@make_from(source="Item(m.randint(5, 5))")
class ByModule:
    made: Item


# `os` is bound by the import of `os.path`.
@dataclass
@keep
@make_from(source="Item(len(os.path.basename('a/bcd')))")
class BySubmodule:
    made: Item


@dataclass
@keep
@make_from(source="Item(Tone.count())")
class ByEnumMethod:
    made: Item


# The same, kept by no macro: a child takes the default as it was judged here.
@dataclass
@make_from(source="Item(make())")
class ParentFunction:
    made: Item


@dataclass
@make_from(source="Item(Cfg.size())")
class ParentStatic:
    made: Item


@dataclass
@make_from(source="Item(m.randint(5, 5))")
class ParentModule:
    made: Item


@dataclass
@keep
@make_from(source="Item(Cfg.same(VAL))")
class ByArgument:
    made: Item


@dataclass
@keep
@make_generic(name="width")
class ByWidth:
    made: Item


@add_get
class Getter:
    pass


@with_total
def summed(xs: list[tuple[int32, int32]]) -> int32:
    return 0
