# An operator returns what its return type says: `-> V` is a mutable `V`. Its
# `self` and operands are readonly, so a result lent from them is spelled
# `readonly[V]`.
from __future__ import annotations
from tpy import Own, int32, readonly
import part_frozen_pure
import part_generic
import part_tuples


class V:
    def __init__(self, n: int32) -> None:
        self.n = n

    # lent: the operand itself, declared readonly
    def __neg__(self) -> readonly[V]:  # tpyc: ok
        return self

    # fresh: a new value, owned by the caller
    def __pos__(self) -> Own[V]:
        return V(self.n)  # tpyc: ok

    # opt_out: the operator's `self` is not readonly
    @readonly(False)
    def __invert__(self) -> V:
        return self  # tpyc: ok

    # global: nothing of `self`, returned as declared
    def __add__(self, o: V) -> V:
        return SHARED  # tpyc: ok

    # container: an element of a global list
    def __sub__(self, o: V) -> V:
        return POOL[0]  # tpyc: ok

    # reflected: the right operand's method
    def __radd__(self, k: int32) -> V:
        return SHARED  # tpyc: ok


SHARED = V(100)
POOL = [V(200), V(300)]


def main() -> None:
    v = V(1)
    w = V(2)
    r = -v  # tpyc: type(readonly[V])
    v.n = 5
    print("lent", r.n)
    f = +v
    f.n += 1  # tpyc: ok
    print("fresh", f.n, v.n)
    i = ~v
    i.n += 1  # tpyc: ok
    print("opt_out", v.n)
    g = v + w
    g.n += 1  # tpyc: ok
    print("global", SHARED.n)
    c = v - w
    c.n += 1  # tpyc: ok
    print("container", POOL[0].n)
    h = 3 + v
    h.n += 100  # tpyc: ok
    print("reflected", SHARED.n)
    part_frozen_pure.main()
    part_generic.main()
    part_tuples.main()


main()
