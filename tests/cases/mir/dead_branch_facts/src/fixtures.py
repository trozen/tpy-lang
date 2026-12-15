# Records and helpers the dead-branch sections share.
from typing import Optional
from tpy import StrView, int32


class Tok:
    s: StrView
    m: Optional[int32]

    def __init__(self, x: str) -> None:
        self.s = x
        self.m = None


class Box:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


class Item:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


def set_v(t: Tok, v: StrView) -> None:
    t.s = v


def bump(b: Box) -> None:
    b.n = 2


def mark(t: Tok) -> None:
    t.m = 3


def ident(t: Tok) -> Tok:
    return t
