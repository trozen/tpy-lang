# Another module's recursive alias read through every spelling binds that
# module's declaration; a mutation through a parameter or result is seen.
from tpy import int32
import q
import part_cycle_a
from part_optional import optional_main

type My = q.Tree
type Same[T] = T


def grow(x: q.Tree) -> None:
    if isinstance(x, list):  # tpyc: ok
        x.append(9)


def first(xs: list[q.Tree]) -> q.Tree | None:
    # The qualified `q.Tree | None` return is the optional of q's wrapper.
    if len(xs) == 0:
        return None
    return xs[0]


def grow_my(x: My) -> None:
    # A local rename names q's declaration.
    if isinstance(x, list):
        x.append(8)


def grow_same(x: Same[q.Tree]) -> None:
    # A generic alias argument names q's declaration.
    if isinstance(x, list):
        x.append(7)


def main() -> None:
    t: q.Tree = [1]
    xs: list[q.Tree] = []
    xs.append(t)
    r = first(xs)
    if r is not None:
        grow(r)
    print("qualified return", xs)
    m: My = [1]
    grow_my(m)
    print("rename", m)
    s: q.Tree = [1]
    grow_same(s)
    print("generic argument", s)
    part_cycle_a.run()
    optional_main()


main()
