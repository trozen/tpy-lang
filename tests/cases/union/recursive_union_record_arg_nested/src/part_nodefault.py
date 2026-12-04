# A record without `__init__` whose field has no default constructor, in the
# cycle: its `Node() = default;` is deleted by C++, still no aggregate. A
# `Literal` field and a zero-length `Array` of such a type do default-construct.
from __future__ import annotations

from typing import Literal

from tpy import Array, int32


class NonDef:
    x: int32

    def __init__(self, x: int32) -> None:
        self.x = x

    def __del__(self) -> None:
        pass


class Node:  # `nd` has no default constructor: `Node() = default;` is deleted
    xs: Array[list[Expr], 1]  # an aggregate member reaching `Expr`
    nd: NonDef


type Expr = tuple[Node, int32] | bool


def value(x: Expr) -> bool:
    return isinstance(x, bool)


class Row:
    tag: Literal[0, 1]  # stored as `int32_t`: `Row() = default;`


class Empty:
    nds: Array[NonDef, 0]  # constructs no NonDef: `Empty() = default;`


def main() -> None:
    print("no default:", value(False), value(True))  # tpyc: ok
    r = Row()  # tpyc: ok
    r.tag = 1
    e = Array[Empty, 1]()  # tpyc: ok
    print("defaulted:", r.tag, len(e))
