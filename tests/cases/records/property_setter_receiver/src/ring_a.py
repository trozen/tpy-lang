# A module of an import cycle stores to a property the other one declares.
from __future__ import annotations
from tpy import int32
import ring_b


class Node:
    c: int32 | None

    def __init__(self) -> None:
        self.c = 1


def known(h: ring_b.Ring, x: Node) -> None:
    if x.c is not None:
        for _ in range(2):
            try:
                v = x.c + 1  # tpyc: warning(/None/)
                print("ring known", v)
            except TypeError:
                print("ring known None")
            h.link = x


def unknown(x: Node) -> None:
    if x.c is not None:
        for _ in range(2):
            try:
                v = x.c + 1  # tpyc: warning(/None/)
                print("ring unknown", v)
            except TypeError:
                print("ring unknown None")
            h = ring_b.mk_ring()
            h.link = x
