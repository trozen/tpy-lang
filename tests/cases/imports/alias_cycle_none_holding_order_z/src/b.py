from __future__ import annotations
from tpy import int32
import z


class Wrap:
    kids: list[Expr]

    def __init__(self) -> None:
        self.kids = []


type Expr = None | int32 | Wrap


def run() -> str:
    w: Expr = None
    return z.relay(w) + " " + z.describe()
