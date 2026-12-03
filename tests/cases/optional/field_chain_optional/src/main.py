# An Optional field read through a field chain (a narrowed link here, other
# links and positions in the parts) takes every one-hop form; a binding aliases.
from fixtures import Holder
import part_receivers
import part_positions
import part_readonly
import part_folded
import part_borrows


def none_test(h: Holder) -> None:
    if h.o is not None:
        # The None test reads the leaf through the narrowed link.
        print("none_test", h.o.q is not None, h.o.n is None)  # tpyc: ok


def truthy(h: Holder) -> None:
    if h.o is not None:
        if h.o.q:  # tpyc: ok
            print("truthy", h.o.q.v)


def bind_whole(h: Holder) -> None:
    if h.o is not None:
        # The whole Optional leaf binds as a pointer into the field.
        q = h.o.q  # tpyc: ok
        if q is not None:
            q.v = 7
    if h.o is not None and h.o.q is not None:
        print("bind_whole", h.o.q.v)


def bind_leaf(h: Holder) -> None:
    assert h.o is not None
    assert h.o.q is not None  # tpyc: ok
    # The leaf narrowed by the assert binds as a reference to the payload.
    q = h.o.q  # tpyc: ok
    q.v = 8
    print("bind_leaf", h.o.q.v)


def bind_record(h: Holder) -> None:
    # A plain record leaf off a chain, through plain and narrowed links.
    r = h.m.r  # tpyc: ok
    r.v = 9
    assert h.o is not None
    s = h.o.r  # tpyc: ok
    s.v = 19
    print("bind_record", h.m.r.v, h.o.r.v)


def print_leaf(h: Holder) -> None:
    if h.o is not None:
        print("print", h.o.n)  # tpyc: ok
        h.o.n = None
        print("print", h.o.n)  # tpyc: ok
        # A reference-type Optional leaf prints through the pointer form.
        print("print", h.o.xs)  # tpyc: ok
        h.o.xs = None
        print("print", h.o.xs)  # tpyc: ok
        # BigInt and str Optional leaves print through the narrowed link.
        print("print", h.o.big)  # tpyc: ok
        print("print", h.o.s)  # tpyc: ok
        h.o.big = None
        h.o.s = None
        print("print", h.o.big, h.o.s)  # tpyc: ok


def walrus(h: Holder) -> None:
    if h.o is not None:
        if (q := h.o.q) is not None:  # tpyc: ok
            q.v = 11
        if h.o.q is not None:
            print("walrus", h.o.q.v)


def ternary(h: Holder, c: bool) -> None:
    # The Optional ternary arm reads the leaf through two links.
    q = h.m.q if c else None  # tpyc: ok
    if q is not None:
        q.v = 12
    if h.m.q is not None:
        print("ternary", c, h.m.q.v)


def ternary_narrowed(h: Holder, c: bool) -> None:
    if h.o is not None:
        # The Optional ternary arm reads the leaf through a narrowed link.
        q = h.o.q if c else None  # tpyc: ok
        if q is not None:
            q.v = 13
        if h.o.q is not None:
            print("ternary_narrowed", c, h.o.q.v)


def ternary_mirrored(h: Holder, c: bool) -> None:
    if h.o is not None:
        # The chain in the else arm takes the same lift as in the then arm.
        q = None if c else h.o.q  # tpyc: ok
        if q is not None:
            q.v = 14
        if h.o.q is not None:
            print("ternary_mirrored", c, h.o.q.v)


# Module level: the same binding off a global holder.
G = Holder(1)
if G.o is not None:
    gq = G.o.q  # tpyc: ok
    if gq is not None:
        gq.v = 41
    if G.o.q is not None:
        print("module", G.o.q.v)


def main() -> None:
    none_test(Holder(1))
    truthy(Holder(2))
    bind_whole(Holder(3))
    bind_leaf(Holder(4))
    bind_record(Holder(5))
    print_leaf(Holder(6))
    walrus(Holder(7))
    ternary(Holder(8), True)
    ternary(Holder(8), False)
    ternary_narrowed(Holder(9), True)
    ternary_narrowed(Holder(9), False)
    ternary_mirrored(Holder(10), True)
    ternary_mirrored(Holder(10), False)
    part_receivers.main()
    part_positions.main()
    part_readonly.main()
    part_folded.main()
    part_borrows.main()


main()
