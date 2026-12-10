# A for head over a reference element into a local a sibling arm declares
# `Base | None` is refused, as its straight-line twin is: re-pointing the
# declared Optional per step has no lowering yet
# (BUGS.md#ref-head-into-declared-optional).
from tpy import int32


class Base:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


def f(c: bool, subs: list[Base]) -> None:
    if c:
        for p in subs:  # tpyc: error(/for-loop rebind of reference-type variable 'p' is not yet supported/)
            print(p.n)
    else:
        p: Base | None = None
        if p is not None:
            p.n += 10


f(True, [Base(1)])
