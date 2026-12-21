# The same declaration imported back through an import cycle is one
# definition, also one a peer binds by a star import (see the peer). `v` is
# declared in the class body: the re-import drops `__init__`-assigned fields
# (BUGS.md#type-param-named-like-class-drops-fields). This star module's name
# sorts before its peer's, whose turn would otherwise come first and not find
# `helper` (BUGS.md#cycle-peer-star-name-not-found).
from tpy import int32
from fixtures import *


class Node:
    v: int32

    def __init__(self) -> None:
        self.v = 1


from part_cycle_peer import Node  # tpyc: ok
import part_cycle_peer


def main() -> None:
    n = part_cycle_peer.make()
    n.v += 1
    print("cycle", n.v, Node().v, part_cycle_peer.label())
