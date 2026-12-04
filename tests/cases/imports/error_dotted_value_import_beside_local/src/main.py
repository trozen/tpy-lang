# A dotted annotation naming a module's function binding is no type, as
# its bare-import twin; a local class of the same short name never answers
# for it.
from tpy import int32
import bridge


class Renamed:
    x: int32

    def __init__(self, x: int32) -> None:
        self.x = x


def f(v: bridge.Renamed) -> int32:  # tpyc: error(/Unknown type: bridge.Renamed/)
    return v.x


print(f(Renamed(1)))
