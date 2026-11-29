# Nullable unions convert with a monostate step; Optional[union] payloads
# and readonly holders.
from tpy import int32, readonly, copy
from fixtures import Node, show


class Pet:
    def __init__(self, p: Node | int32 | None) -> None:
        # The borrowed argument is copied into the field: no copy() spells it.
        self.p = p  # tpyc: warning(/copies/)


def describe(p: Node | int32 | None) -> int32:
    if p is None:
        return -1
    if isinstance(p, Node):
        return p.v
    return p


def bump_n(p: Node | int32 | None) -> None:
    if isinstance(p, Node):
        p.v += 1


def describe_ro(p: readonly[Node | int32 | None]) -> int32:
    if isinstance(p, Node):
        return p.v
    if isinstance(p, int32):
        return p
    return -1


def describe_ro_w(p: readonly[Node | int32 | None], w: Node) -> int32:
    # Writes through a second alias first: a copied `p` would not see it.
    w.v += 10
    return describe_ro(p)


def ro(h: readonly[Pet], w: Node) -> int32:
    p = h.p  # a readonly holder's field: a read borrow of it
    return describe_ro_w(p, w)


def main() -> None:
    pet = Pet(Node(4))
    a = pet.p
    bump_n(a)  # nullable field into a local
    a2 = pet.p
    print("null_field", describe(a2))
    pp = pet.p
    if isinstance(pp, Node):
        print("null_ro", ro(pet, pp))
    c = copy(a)  # nullable copy
    bump_n(c)
    print("null_copy", describe(a), describe(c))
    v: Node | int32 | None = None
    v = Node(30)  # a reseat of a local declared with no slot: a fresh slot
    bump_n(v)
    print("inline_slot", describe(v))
    none = Pet(None)
    n2 = none.p
    print("null_none", describe(n2))
