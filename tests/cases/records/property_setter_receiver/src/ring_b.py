from __future__ import annotations
from tpy import int32, Own
import ring_a


class Linked:
    @property
    def link(self) -> int32:
        return 0

    @link.setter
    def link(self, v: ring_a.Node) -> None:
        v.c = None


class Ring(Linked):
    pass


def mk_ring() -> Own[Ring]:
    return Ring()
