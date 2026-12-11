from __future__ import annotations
from tpy import int32
import a


class Wrap:
    kids: list[Expr]

    def __init__(self) -> None:
        self.kids = []


type Expr = None | int32 | Wrap


def run() -> str:
    w: Expr = None
    return a.relay(w) + " " + a.describe()
