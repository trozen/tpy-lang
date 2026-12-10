# A borrow-source declaration compiles where its reassignment twin does and
# aliases its source; each section writes through the local after binding.
from __future__ import annotations
from fixtures import P, B, H
import part_const
import part_element
import part_loan
import part_closed
import part_sources
import part_positions
import part_shapes
import part_kinds


def prop(h: H, d: P) -> None:
    # A `@property` read into a reassigned local.
    v = h.pp  # tpyc: ok
    v.n += 10
    print("prop", h.p.n)
    v = d
    v.n += 1


def opt_name(h: H, d: P) -> None:
    # A record name into an Optional local, reassigned.
    o: P | None = d  # tpyc: ok
    if o is not None:
        o.n += 30
    print("opt_name", d.n)
    o = h.p


def call_field(h: H, d: P) -> None:
    # A field off a borrowing call, reassigned.
    j = h.geth().p  # tpyc: ok
    j.n += 40
    print("call_field", h.p.n)
    j = d


def select(h: H, d: P, c: bool) -> None:
    # A select of two elements, reassigned.
    x = h.xs[0] if c else h.xs[1]  # tpyc: ok
    x.n += 20
    print("select", h.xs[0].n)
    x = d


def union_field(h: H) -> None:
    # A member field into a pointer union.
    u: P | B = h.a  # tpyc: ok
    if isinstance(u, P):
        u.n += 33
    print("union_field", h.a.n)


def opt_select(h: H, d: P, c: bool) -> None:
    # An Optional select with a None arm, reassigned.
    y: P | None = h.o if c else None  # tpyc: ok
    if y is not None:
        y.n += 50
    if h.o is not None:
        print("opt_select", h.o.n)
    y = d


def opt_call(h: H, d: P) -> None:
    # A borrowed `P | None` call result, reassigned.
    z: P | None = h.find(1)  # tpyc: ok
    if z is not None:
        z.n += 60
    print("opt_call", h.p.n)
    z = d


def tuple_elem(h: H) -> None:
    # A record element of a tuple field.
    t = h.t[0]  # tpyc: ok
    t.n += 70
    print("tuple_elem", h.t[0].n)


def pointer_alias(h: H, d: P) -> None:
    # A pointer local's second name, reassigned.
    p = h.p
    p = d
    alias = p  # tpyc: ok
    alias.n += 90
    print("pointer_alias", d.n)
    alias = h.p


def readonly_call_field(h: H) -> None:
    # A field off a call returning `readonly[H]`: a const reference that
    # still sees a write made through the holder.
    j = h.peek_ro().jar  # tpyc: ok
    h.jar.n += 1
    print("readonly_call_field", j.n)


def main() -> None:
    h = H()
    d = P(9)
    prop(h, d)
    opt_name(h, d)
    call_field(h, d)
    select(h, d, True)
    union_field(h)
    opt_select(h, d, True)
    opt_call(h, d)
    tuple_elem(h)
    pointer_alias(h, d)
    readonly_call_field(h)
    part_const.main()
    part_element.main()
    part_loan.main()
    part_closed.main()
    part_sources.main()
    part_positions.main()
    part_shapes.main()
    part_kinds.main()


main()
