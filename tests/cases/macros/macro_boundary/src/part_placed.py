# Defaults kept in `dep` or here, edited, placed as a parameter's default, or
# made by a factory calling functions of `dep`.
from dataclasses import dataclass
from typing import Final

from tpy import int32, int64
import dep
from dep import ParentFunction, ParentModule, ParentStatic
from cmac import (add_getter, add_param, keep, make_from, make_generic, place,
                  place_inherited, place_member, place_recalled)

VAL: Final[int32] = 100
TOP: Final[int32] = 100
NEW: Final[int32] = 100


class Limits:
    TOP: Final[int32] = 1
    LOW: Final[int32] = 2


# Another member of dep's `Limits`, of dep's `Tone`, which nothing here names,
# and of `tpy`, likewise.
@place_member(source="Limited", member="LOW")
class OtherConstant:
    x: int32 = 0


@place_member(source="Limited", member="LOW", rebuilt=True)
class Rebuilt:
    x: int32 = 0


@place_member(source="Toned", member="BLUE")
class OtherMember:
    x: dep.Tone


@place_member(source="Converted", member="int64")
class OtherMethod:
    x: int64 = 0


@keep
class Near:
    x: int32 = Limits.TOP


# The module's `Limits`, not the class's own.
@place_member(source="Near", member="LOW")
class Nested:
    class Limits:
        LOW: Final[int32] = 60

    x: int32 = 0


class Base:
    TOP: Final[int32] = 7
    x: int32 = TOP


class Middle(Base):
    z: int32 = 0


# A grandparent's default, read in the grandparent.
@place_inherited
class Leaf(Middle):
    y: int32


# dep's `VAL` under a name of this class, as in `Written`; kept as it was; and
# in a method with a type parameter of that name.
@add_getter(source="InMethod", renamed="NEW")
class Renamed:
    NEW: Final[int32] = 60


class Written:
    NEW: Final[int32] = 60

    def get(self, p: int32 = NEW) -> int32:
        return p


@add_getter(source="InMethod")
class AsGiven:
    VAL: Final[int32] = 60


@add_getter(source="InMethod", type_param="VAL")
class Generic:
    pass


# Another member of dep's `Limits` and `Tone` in a parameter's default.
@add_param(source="Limited", member="LOW")
class ParamConstant:
    x: int32 = 0


@add_param(source="Toned", member="BLUE")
class ParamMember:
    x: dep.Tone = dep.Tone.RED


def make() -> int32:
    return 100


def other() -> int32:
    return 101


def width[T](v: T) -> int32:
    return 100


class Cfg:
    @staticmethod
    def size() -> int32:
        return 100

    @staticmethod
    def big() -> int32:
        return 100

    @staticmethod
    def same(n: int32) -> int32:
        return 100


# Each calls what it calls in dep; `m` names nothing here.
@dataclass
@place(source="ByFunction")
class ByFunction:
    made: dep.Item


@dataclass
@place(source="ByStatic")
class ByStatic:
    made: dep.Item


@dataclass
@place(source="ByModule")
class ByModule:
    made: dep.Item


# A parent's factory in the child's `__init__`, and on a field of the child.
@dataclass
@place_inherited
class ChildFunction(ParentFunction):
    own: dep.Item


@dataclass
@place_inherited
class ChildStatic(ParentStatic):
    own: dep.Item


@dataclass
@place_inherited
class ChildModule(ParentModule):
    own: dep.Item


# dep's `os.path`; nothing here binds `os`.
@dataclass
@place(source="BySubmodule")
class BySubmodule:
    made: dep.Item


@add_param(source="BySubmodule")
class ParamSubmodule:
    made: dep.Item


# An enum converted from a value, reached through its module.
@dataclass
@keep
@make_from(source="dep.Shade(dep.Tone(2))")
class ByEnum:
    made: dep.Shade


@dataclass
@place(source="ByEnum")
class FromEnum:
    made: dep.Shade


class Inner:
    @staticmethod
    def size() -> int32:
        return 100


# A nested class's method, then called from another class of this module.
@dataclass
@keep
@make_from(source="dep.Item(Inner.size())")
class ByInner:
    class Inner:
        @staticmethod
        def size() -> int32:
            return 6

    made: dep.Item


@dataclass
@place(source="ByInner")
class FromInner:
    made: dep.Item


# Explicit type arguments move with the call, bare and dotted.
@dataclass
@place(source="ByWidth")
class FromWidth:
    made: dep.Item


@dataclass
@keep
@make_generic(name="grown", module="dep")
class ByGrown:
    made: dep.Item


@dataclass
@place(source="ByGrown")
class FromGrown:
    made: dep.Item


# The same factories as a parameter's default.
@add_param(source="ByFunction")
class ParamFunction:
    made: dep.Item


@add_param(source="ByArgument")
class ParamStatic:
    made: dep.Item


@add_param(source="ByModule")
class ParamModule:
    made: dep.Item


# The callee edited: a new name is this module's, a method still dep's class's.
@dataclass
@place_recalled(source="ByFunction", name="other")
class OtherFunction:
    made: dep.Item


@dataclass
@place_recalled(source="ByStatic", name="big")
class OtherStatic:
    made: dep.Item


def main() -> None:
    print("placed member", OtherConstant().x, Rebuilt().x,
          OtherMember().x == dep.Tone.BLUE, OtherMethod().x, Near().x,
          Nested().x)
    print("placed from a grandparent", Leaf().y)
    print("placed as a parameter", Renamed().get(), Written().get(),
          AsGiven().get(), Generic().get("a"), ParamConstant().get(),
          ParamMember().get() == dep.Tone.BLUE)
    print("placed factory", ByFunction().made.v, ByStatic().made.v,
          ByModule().made.v, make(), Cfg.size())
    a, b, c = ChildFunction(), ChildStatic(), ChildModule()
    print("placed in a child", a.made.v, a.own.v, b.made.v, b.own.v, c.made.v, c.own.v)
    print("placed nested method", ByInner().made.v, FromInner().made.v, Inner.size())
    print("placed type arguments", FromWidth().made.v, ByGrown().made.v,
          FromGrown().made.v, width[int64](7))
    print("placed factory as a parameter", ParamFunction().get(), ParamStatic().get(),
          ParamModule().get(), ParamFunction().get(dep.Item(9)))
    print("placed submodule function", BySubmodule().made.v, ParamSubmodule().get())
    print("placed enum", ByEnum().made.tone == dep.Tone.BLUE,
          FromEnum().made.tone == dep.Tone.BLUE)
    print("placed callee edited", OtherFunction().made.v, OtherStatic().made.v, other(),
          Cfg.big(), Cfg.same(1))
