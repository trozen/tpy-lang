# A `@native` method takes its call arguments as const as its TPy twin with
# the same declaration does; static_asserts in native_types.hpp pin each slot.
__tpy__ = {"includes": ["native_types.hpp"]}
from tpy import int32, readonly
from tpy.extern import native
from fixtures import P, Shape, Sq
import part_plain
import part_union
import part_generic


@native
class Holder:
    def __init__(self) -> None: ...

    @readonly
    def tup(self, t: tuple[P, int32]) -> int32: ...

    @readonly
    def dyn(self, d: Shape) -> int32: ...


class TwinHolder:
    k: int32

    def __init__(self) -> None:
        self.k = 1

    @readonly
    def tup(self, t: tuple[P, int32]) -> int32:
        return t[0].n + t[1] + self.k

    @readonly
    def dyn(self, d: Shape) -> int32:
        return d.area() + self.k


def main() -> None:
    p = P(1)
    sq = Sq(3)
    h = Holder()
    t = TwinHolder()
    # The subject: the binding's tuple slot holds `const P*`, as the twin's.
    print("tup:", h.tup((p, 1)), t.tup((p, 1)))  # tpyc: ok
    # The subject: the binding's adapter is passed as is, as the twin's.
    print("dyn:", h.dyn(Sq(2)), t.dyn(Sq(2)))  # tpyc: ok
    print("dyn lvalue:", h.dyn(sq), t.dyn(sq))  # tpyc: ok
    # `p` and `sq` crossed by reference: a later write shows through each
    p.n = 5
    sq.s = 4
    print("tup after:", h.tup((p, 1)), t.tup((p, 1)))
    print("dyn after:", h.dyn(sq), t.dyn(sq))
    part_plain.main()
    part_union.main()
    part_generic.main()


main()
