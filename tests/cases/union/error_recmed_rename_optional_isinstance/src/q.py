from __future__ import annotations
from tpy import int32


class Box:
    kids: list[Expr]

    def __init__(self, kids: list[Expr]):
        self.kids = kids


type Expr = int32 | Box
type One = Expr
