__tpy__ = {"mod": "ext"}
# @property on an exposed class crosses as a computed getset: the getter is a
# zero-arg method return site (full method boundary set, incl. containers),
# the setter a one-param method param site. A getter-only property is
# read-only and `del` raises AttributeError on any property (no deleters); a
# setter takes what a method parameter takes, an exposed class, an Optional of
# one and a Span included, and lends it as the method does (class Sink); a
# raise inside either accessor crosses like a method raise. `_`-named
# properties are internal (never a Python attribute; ext-only, ext_checks.py).
from enum import IntEnum
from typing import Optional
from tpy import int32, Own, readonly, Span, ValueType
from tpy.extern import export


@export
class Color(IntEnum):
    RED = 1
    GREEN = 2
    BLUE = 3


@export
class Rect:
    name: str
    _w: int32
    _h: int32
    _color: Color
    _tags: list[int32]

    def __init__(self, w: int32, h: int32) -> None:
        self.name = "rect"
        self._w = w
        self._h = h
        self._color = Color.RED
        self._tags = []

    @property
    def area(self) -> int32:
        return self._w * self._h

    @property
    def width(self) -> int32:
        return self._w

    @width.setter
    def width(self, v: int32) -> None:
        if v < 0:
            raise ValueError("negative width")
        self._w = v

    @property
    def label(self) -> str:
        if self._w > 100:
            raise ValueError("too wide to label")
        return "rect"

    @property
    def dims(self) -> Own[list[int32]]:
        return [self._w, self._h]

    @property
    def color(self) -> Color:
        return self._color

    @color.setter
    def color(self, c: Color) -> None:
        self._color = c

    @property
    def tags(self) -> Own[list[int32]]:
        out: list[int32] = []
        for t in self._tags:
            out.append(t)
        return out

    @tags.setter
    def tags(self, v: list[int32]) -> None:
        self._tags = v  # tpyc: warning(/copies list\[int32\] into field/)

    @property
    def blob(self) -> bytes:
        return b"pb"

    @property
    def mapping(self) -> Own[dict[str, int32]]:
        return {"w": self._w, "h": self._h}

    @property
    def _diag(self) -> int32:
        return self._w + self._h

    @property
    def _scale(self) -> int32:
        return self._w

    @_scale.setter
    def _scale(self, v: int32) -> None:
        self._w = v


@export
class Inner:
    x: int32

    def __init__(self, x: int32) -> None:
        self.x = x


@export
class Point(ValueType):
    x: int32

    def __init__(self, x: int32) -> None:
        self.x = x


@export
class Sink:
    _inner: Inner
    _maybe: Optional[Inner]
    _point: Point
    _total: int32
    _xs: list[int32]

    def __init__(self) -> None:
        self._inner = Inner(0)
        self._maybe = None
        self._point = Point(0)
        self._total = 0
        self._xs = []

    @property
    def total(self) -> int32:
        return self._total

    # An exposed class is lent: the write reaches the caller's object.
    @property
    def inner(self) -> int32:
        return self._inner.x

    @inner.setter
    def inner(self, v: Inner) -> None:
        v.x += 10
        self._inner.x = v.x

    @property
    def kept(self) -> int32:
        return self._inner.x

    @kept.setter
    def kept(self, v: Inner) -> None:
        self._inner = v  # tpyc: warning(/copies/)

    @property
    def opt(self) -> int32:
        return self._inner.x

    @opt.setter
    def opt(self, v: Optional[Inner]) -> None:
        if v is not None:
            v.x += 10
        else:
            self._inner.x = -1

    @property
    def point(self) -> int32:
        return self._total

    @point.setter
    def point(self, p: Point) -> None:
        self._total = p.x

    # The object stored whole and read back.
    @property
    def maybe(self) -> int32:
        return self._maybe.x if self._maybe is not None else -1

    @maybe.setter
    def maybe(self, v: Optional[Inner]) -> None:
        self._maybe = v  # tpyc: warning(/copies/)

    @property
    def whole(self) -> Point:
        return self._point

    @whole.setter
    def whole(self, p: Point) -> None:
        self._point = p

    @property
    def data(self) -> int32:
        return self._total

    @data.setter
    def data(self, v: Span[readonly[int32]]) -> None:
        for e in v:
            self._total += e

    @property
    def owned(self) -> int32:
        return len(self._xs)

    @owned.setter
    def owned(self, v: Own[list[int32]]) -> None:
        self._xs = v

    # A list or a Span is copied in at the boundary, so a write to it is lost.
    @property
    def fill(self) -> int32:
        return self._total

    @fill.setter
    def fill(self, v: list[int32]) -> None:  # tpyc: warning(/property 'fill' setter: list parameter 'v' is copied in/)
        v.append(9)
        self._total = len(v)

    @property
    def zero(self) -> int32:
        return self._total

    @zero.setter
    def zero(self, v: Span[int32]) -> None:  # tpyc: warning(/property 'zero' setter: Span parameter 'v' is copied in/)
        v[0] = 9
        self._total = v[0]
