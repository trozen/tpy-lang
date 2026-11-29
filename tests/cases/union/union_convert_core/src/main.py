# Union-to-union form conversions (storage <-> borrow, mutable -> read
# borrow) at each position: aliasing cells mutate through the borrow after
# the boundary, read-only cells read through an alias the callee writes.
from tpy import int32, Own
from fixtures import Node, Holder, show, bump, peek
import part_scopes
import part_elements
import part_nullable
import part_wrap
import part_shadow
import part_nomove


class Spot:
    def __init__(self, v: int32) -> None:
        self.v = v


def spot(u: Spot | int32) -> int32:
    if isinstance(u, Spot):
        return u.v
    return u


def first(h: Holder) -> Node | int32:
    return h.u  # field returned as a borrow


def make(k: int32) -> Own[Node | int32]:
    u: Node | int32 = Node(k)
    return u  # owned last-use return moves the pointee out


def field_val(h: Holder) -> int32:
    x = h.u
    return show(x)


def param_ro(u: Node | int32, n: Node) -> int32:
    bump(u)  # written through: `u` is a mutable borrow
    return peek(u, n)  # mutable borrow param passed read-only


def main() -> None:
    n = Node(1)
    h = Holder(n)
    hn = h.u
    if isinstance(hn, Node):
        # field into a local: a borrow of the field
        a = h.u
        bump(a)
        print("field_local", field_val(h))
        # local passed read-only
        print("local_ro", peek(a, hn))
        print("param_ro", param_ro(a, hn))
        # borrow return
        b = first(h)
        bump(b)
        print("ret_borrow", field_val(h))
    # owned last-use return
    print("ret_owned", show(make(4)))
    # reseat through the slot
    r: Node | int32 = Node(7)
    bump(r)
    r = Node(20)
    bump(r)
    print("reseat", show(r))
    # field write from a borrowed param (warned copy): read only afterwards
    h2 = Holder(Node(3))
    h2.set(r)
    print("field_write", field_val(h2))
    part_scopes.main()
    part_elements.main()
    part_nullable.main()
    part_wrap.main()
    part_shadow.main()
    part_nomove.main()


main()
# A module-level comprehension variable named like a record of this module
# hides it in the module initializer's body.
spots: list[Spot | int32] = [Spot(3)]
print("shadow_module", [spot(spots[0]) for Spot in range(1)])
