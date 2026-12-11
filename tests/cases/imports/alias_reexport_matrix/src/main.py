# A type alias is its declaration wherever it is imported from the module
# that declares it -- plain, recursive, generic, qualified, a `tpy` alias
# renamed, from an import-cycle peer -- and through star imports (one and
# two hops, `tpy` aliases included, in part_star / part_star_hop).
from tpy import Own, int32
from tpy import float64 as F
from shapes import Circle, GTree, Rect, Row, Shape, Tree
from cycle_b import push
from cycle_a import Node
from gen_fns import consume, make, pair
import part_star
import part_star_hop
import part_width
import shapes

# A `type` alias named like the module alias it names is that alias, not a
# self-reference.
type Count = shapes.Count


def grow(s: Shape) -> None:
    if isinstance(s, Circle):
        s.r += 10
    else:
        s.w += 20


def add_leaf(t: Tree) -> None:
    if isinstance(t, list):
        t.append(5)


def size(t: Tree) -> int:
    if isinstance(t, list):
        return len(t)
    return 1


def node_size(n: Node) -> int:
    if isinstance(n, list):
        return len(n)
    return 1


def gmake(n: int32) -> Own[GTree[int32]]:
    return n


def gsize(t: GTree[int32]) -> int32:
    match t:
        case list() as branches:
            return len(branches)
        case _:
            return 1


def qmake(n: int32) -> Own[shapes.GTree[int32]]:
    return n


def qsize(t: shapes.GTree[int32]) -> int32:
    match t:
        case list() as branches:
            return len(branches)
        case _:
            return 1


def push_row(r: Row[int32]) -> None:
    r.append(4)


def half(x: F) -> F:
    return x / 2


def big() -> Count:
    return 5000000000


def precise(x: shapes.Wide) -> bool:
    return x == 16777217.0


def main() -> None:
    # plain: the mutation through the alias is seen by the caller
    c = Circle(1)
    grow(c)  # tpyc: ok
    print("plain", c.r)
    # recursive: the list appended to through the alias is the caller's
    t: Tree = [1, 2]
    add_leaf(t)  # tpyc: ok
    print("recursive", size(t), size(5))
    # generic recursive, by name and qualified through its module
    print("generic", gsize(gmake(7)), qsize(qmake(8)))
    # generic recursive reached only through another module's signatures
    a, n = pair()
    print("signatures", consume(make()), consume(a), n)
    # generic plain: a list the callee appends to through the alias
    row = [1, 2, 3]
    push_row(row)  # tpyc: ok
    print("row", len(row))
    # import-cycle peer's own alias
    nd: Node = [1]
    push(nd)  # tpyc: ok
    print("cycle", node_size(nd))
    # a `tpy` alias, renamed at the import
    print("tpy", half(3.0))
    part_star.main()
    part_star_hop.main()
    # a module's own alias of an imported name leaves the import's body
    print("width", precise(16777217.0), part_width.narrow(1.5))
    print("dotted_same", big())


main()
