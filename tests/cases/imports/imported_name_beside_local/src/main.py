# An imported name names what its defining module binds, never a local type
# of the same short name: an imported alias beside a local alias, enum or
# class, an imported class beside a local protocol -- `as R` here, `as _` in
# the parts. A re-export stops at the module's own `type` alias.
from __future__ import annotations

from enum import Enum
from typing import Protocol

import part_wc_alias
import part_wc_bridge
import part_wc_class
import part_wc_enum
import part_wc_proto
import part_wc_str
from bridge import Renamed as B
from defs import Count as C
from defs import Duo as D
from defs import Point as P
from defs import Text as S
from defs import Total as N
from defs import Wide as W
from tpy import int32

type Wide = float
type Text = int32
type Duo[T] = tuple[T, int32]


class Count(Enum):
    A = 1


class Total:
    def __init__(self, v: int32) -> None:
        self.v = v


class Point(Protocol):
    def f(self) -> int32: ...


def wide() -> W:
    x: W = 5000000000  # `W` is the imported int64 alias, not the local float
    return x


def ident(s: S) -> S:  # `S` is the imported str alias, not the local int32
    return s


def bump(p: P) -> P:  # `P` is the imported class, not the local protocol
    p.x += 1
    return p


def main() -> None:
    c: C = 5000000000  # the imported alias beside a local enum
    n: N = 5000000000  # the imported alias beside a local class
    d: D[int32] = (1, 5000000000)  # the imported generic alias
    e: Duo[int32] = (2, 3)
    b: B = 5000000000  # the bridge's alias, not the class it imported first
    p = P(1)
    q = bump(p)
    q.x += 1
    print("R alias:", wide(), ident("text"), c, n, Count.A.value, Total(3).v)
    print("R class:", p.x, q.x)
    print("R generic alias:", d, e)
    print("R bridge alias:", b)
    part_wc_alias.main()
    part_wc_bridge.main()
    part_wc_str.main()
    part_wc_enum.main()
    part_wc_class.main()
    part_wc_proto.main()


main()
