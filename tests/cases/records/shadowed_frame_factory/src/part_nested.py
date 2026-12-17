# A record nested in a record whose member hides class `Shade`: the nested
# record's out-of-class frame factory prints in the shadow context it
# inherits from the enclosing record.
from typing import Iterator
from tpy import int32


# The class Outer's member hides, local to this module.
class Shade:
    def __init__(self, v: int32) -> None:
        self.v = v


class Outer:
    class Inner:
        # generator of a nested record, borrowed-tuple parameter
        def pairs(self, t: tuple[Shade, int32]) -> Iterator[int32]:  # tpyc: ok
            yield t[0].v * t[1]
            t[0].v += 1
            yield t[0].v * t[1]

    # The member hiding class `Shade` inside Outer's C++ scope.
    def Shade(self) -> int32:
        return 9


def main() -> None:
    i = Outer.Inner()
    s = Shade(2)
    for x in i.pairs((s, 3)):
        print("nested:", x)
    print("nested after:", s.v, Outer().Shade())
