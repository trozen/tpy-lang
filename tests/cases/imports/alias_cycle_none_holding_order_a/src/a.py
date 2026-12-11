from __future__ import annotations
from tpy import int32
import b


def describe(x: b.Expr | None = None) -> str:  # tpyc: ok
    # b.Expr is recursive through b's class and holds None; read from a
    # cycle peer compiled before b.
    if x is None:
        return "nothing"
    return "something"


def relay(x: b.Expr) -> str:
    return describe(x)
