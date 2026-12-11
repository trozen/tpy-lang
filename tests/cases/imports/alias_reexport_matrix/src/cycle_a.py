# Declares an alias its import-cycle peer imports.
from tpy import int32
import cycle_b

type Node = int32 | list[Node]


def peer_name() -> str:
    return cycle_b.name()
