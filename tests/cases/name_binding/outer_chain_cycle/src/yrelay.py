# Relays a star and explicit imports; part of the cycle.
from tpy import int32
from xdefs import *
from leaf import list, seen, step


def relayed(c: Cell) -> None:
    c.n += len("relay")
