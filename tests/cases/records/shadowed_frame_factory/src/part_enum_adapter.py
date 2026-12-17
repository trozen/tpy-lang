# A @dynamic protocol over a module-local enum, in a module of an import
# cycle (with part_enum_peer): the Adapter / RefAdapter overrides spell the
# enum qualified, and the cycle's forward header defines it before them.
from enum import Enum
from typing import Protocol
from tpy import dynamic, int32
from tplib import Box
import part_enum_peer


class Color(Enum):
    RED = 1
    BLUE = 2


@dynamic
class Painter(Protocol):
    def paint(self, c: Color) -> Color: ...


class Brush:
    count: int32

    def __init__(self) -> None:
        self.count = 0

    def paint(self, c: Color) -> Color:
        self.count += 1
        return Color.BLUE if c == Color.RED else Color.RED


def use(p: Painter, c: Color) -> Color:
    return p.paint(c)


def main() -> None:
    # Owned adapter over the local enum.
    owned: Box[Painter] = Box(Brush())  # tpyc: ok
    print("enum adapter:", owned.get().paint(Color.RED).name)
    b = Brush()
    # Borrowed adapter: the call writes the caller's Brush.
    got = use(b, Color.BLUE)  # tpyc: ok
    print("enum ref adapter:", got.name, b.count, part_enum_peer.tag())
