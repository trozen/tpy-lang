# Relays a star and explicit imports; part of the cycle.
from tpy import int32
from cdefs import *
from leaf import list, seen, step


def relayed(c: Cell) -> None:
    c.n += len("relay")
