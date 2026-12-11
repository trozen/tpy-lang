# An import-cycle peer's alias, from-imported: a parameter mutation is
# visible to the caller.
from part_cycle_b import Tree, Leaf
import part_cycle_b


def grow(x: Tree) -> None:
    if isinstance(x, list):
        x.append(9)


def bump(x: Tree) -> None:
    if isinstance(x, Leaf):
        x.n += 1


def tag() -> str:
    return "t"


def run() -> None:
    t: Tree = [1]
    grow(t)
    print("cycle grow", t)
    n: Tree = Leaf()
    # Both calls warn a copy that does not happen: the bump is seen
    # (BUGS.md#member-into-wrapper-param-false-copy-warning).
    bump(n)  # tpyc: warning(/copies Leaf into Tree parameter 'x'/)
    bump(n)  # tpyc: warning(/copies Leaf into Tree parameter 'x'/)
    if isinstance(n, Leaf):
        print("cycle bump", n.n)
    print("cycle", part_cycle_b.use())
