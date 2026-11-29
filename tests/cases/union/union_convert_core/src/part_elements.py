# Conversions of container elements: list and dict elements into locals and
# parameters, a loop element at a mutable parameter, container stores and
# literals of a union name, copy(), a ternary arm, an Own parameter.
from tpy import int32, Own, copy
from fixtures import Node, Leaf, Holder, show, bump, peek, val
import part_sinks


def pick(h: Holder, p: Node | int32, c: bool) -> None:
    t = p if c else h.u  # the field arm is lifted to the borrow
    bump(t)


# Lent on, never consumed: the Own parameter is the conversion's source.
def take_own(u: Own[Node | int32]) -> int32:  # tpyc: warning(/never consumed/)
    bump(u)  # the owned storage lent to a borrow parameter
    return show(u)


def stores(w: Node | Leaf, u: Node | int32) -> None:
    # Each store of a borrowed union copies it: no copy() spells it.
    ys: list[Node | Leaf] = [w]  # tpyc: warning(/copies/)
    print("literal", val(ys[0]))
    zs: list[Node | Leaf] = [Leaf(1)]
    zs[0] = w  # tpyc: warning(/copies/)
    print("setitem", val(zs[0]))
    xs: list[Node | int32] = [Node(5), 7]
    xs[1] = u  # tpyc: warning(/copies/)
    print("setitem_mixed", show(xs[1]))
    xs.append(u)  # tpyc: warning(/copies/)
    print("append", show(xs[2]))
    print("own_param", take_own(copy(u)), show(u))


def bump_nl(u: Node | Leaf) -> None:
    if isinstance(u, Node):
        u.v += 1


def mut_val(u: Node | Leaf) -> int32:  # tpyc: mir(covered)
    bump_nl(u)
    return val(u)  # a mutable borrow passed read-only, read by MIR


def alias_param(u: Node | Leaf) -> int32:  # tpyc: mir(covered)
    b = u  # tpyc: mir_borrows(b, u[alt0]|u[alt1])
    bump_nl(b)  # written through the alias: the parameter's object changes
    return val(b)


def main() -> None:
    xs: list[Node | int32] = [Node(5), 7]
    e = xs[0]
    bump(e)  # element into a local, mutated through it
    print("elem_local", show(xs[0]))
    bump(xs[0])  # element into a param
    print("elem_param", show(xs[0]))
    first = xs[0]
    if isinstance(first, Node):
        print("elem_ro", peek(xs[0], first))
    for el in xs:
        bump(el)  # a loop element at a mutable parameter: written in place
    print("loop_bump", show(xs[0]), show(xs[1]))
    d: dict[str, Node | int32] = {"a": Node(1)}
    dv = d["a"]
    bump(dv)  # dict value into a local
    print("dict_local", show(d["a"]))
    da = d["a"]
    if isinstance(da, Node):
        print("dict_param", peek(d["a"], da))  # dict value into a param
    u: Node | int32 = Node(2)
    c = copy(u)  # an explicit copy: mutating it leaves the original
    bump(c)
    print("copy", show(u), show(c))
    stores(Node(3), Node(4))
    nl = Node(6)
    print("mir_ro", mut_val(nl), nl.v)
    print("mir_alias", alias_param(nl), nl.v)
    th = Holder(Node(1))
    nn = Node(9)
    pick(th, nn, False)
    tu = th.u
    print("ternary", show(tu))
    part_sinks.main()
