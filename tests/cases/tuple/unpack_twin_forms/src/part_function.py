# Function-body unpacks whose targets bind as `p = t[i]` does: each target
# points at its element, and a rebind re-points it without writing the
# element. Every section mutates after the boundary, so a copy shows.
from tpy import int32
from fixtures import P, Holder, make


# free function: `p, n = t` then `p = q`
def rebind_after_unpack() -> None:  # tpyc: mir(certified)
    t = (P(1), 5)
    q = P(2)
    p, n = t  # tpyc: ok mir_borrows(p, t[0])
    p.x += 10  # writes t[0]: the target points at the element
    print("fn_rebind", t[0].x, n)
    p = q  # tpyc: ok mir_borrows(p, q) -- re-points p; t[0] is untouched
    p.x += 100
    print("fn_rebind", t[0].x, q.x, p.x)


# a repeated target: the last element wins
def repeated_target() -> None:  # tpyc: mir(certified)
    t = (P(1), P(2))
    p, p = t  # tpyc: ok mir_borrows(p, t[1])
    p.x += 10  # writes t[1]
    print("fn_repeat", t[0].x, t[1].x)


# an owned holder: the target takes over the call's element
def owned_holder() -> None:
    q = P(7)
    p, n = make(3)  # tpyc: ok
    p.x += 1
    print("fn_owned", p.x, n)
    p = q  # tpyc: ok -- re-points p at q
    p.x += 1
    print("fn_owned", p.x, q.x)


# a for-head target over a list of pairs, rebound inside the loop
def loop_head() -> None:
    xs = [(P(1), 1), (P(2), 2)]
    q = P(50)
    for p, n in xs:  # tpyc: ok
        p.x += n  # writes the list's element
        p = q  # tpyc: ok
        p.x += 1
    print("fn_loop", xs[0][0].x, xs[1][0].x, q.x)


# a field holder: the target points into the field's tuple, then is
# rebound, which puts it on the pointer-target path
def field_holder() -> None:  # tpyc: mir(certified)
    h = Holder()
    q = P(9)
    p, n = h.pair  # tpyc: ok mir_borrows(p, h.pair[0])
    p.x += 40  # writes h.pair[0]
    print("fn_field", h.pair[0].x, n)
    p = q  # tpyc: ok mir_borrows(p, q)
    p.x += 1  # writes q, not h.pair[0]
    print("fn_field_rebind", h.pair[0].x, q.x, p.x)


# a pointer-repr Optional target: `p, n = t` over `tuple[P | None, int]`,
# then rebound and written through
def optional_rebind(t: tuple[P | None, int], q: P) -> None:
    p, n = t  # tpyc: ok
    if p is not None:
        p.x += 10  # writes t[0]
    p = q  # tpyc: ok
    p.x += 100  # writes q, not t[0]
    first = t[0]
    print("fn_opt_rebind", first.x if first is not None else -1, q.x, p.x, n)


class Duo:
    pair: tuple[P, int]
    other: P

    def __init__(self) -> None:
        self.pair = (P(1), 2)
        self.other = P(5)

    # a method body: unpack a field of self, then rebind to another field
    def run(self) -> None:  # tpyc: mir(certified)
        p, n = self.pair  # tpyc: ok mir_borrows(p, self.pair[0])
        p.x += 10  # writes self.pair[0]
        p = self.other  # tpyc: ok mir_borrows(p, self.other)
        p.x += 100  # writes self.other
        print("fn_method", self.pair[0].x, self.other.x, p.x, n)


# a repeated target over Optional elements: the last element wins
def optional_repeated(t: tuple[P | None, P | None]) -> None:
    p, p = t  # tpyc: ok
    if p is not None:
        p.x += 10  # writes t[1]
    a = t[0]
    b = t[1]
    print("fn_opt_repeat", a.x if a is not None else -1,
          b.x if b is not None else -1)


class OptHolder:
    opair: tuple[P | None, int32]

    def __init__(self) -> None:
        self.opair = (P(1), 3)


# an Optional element held in a field, unpacked and rebound
def optional_field_rebind() -> None:
    h = OptHolder()
    q = P(2)
    p, n = h.opair  # tpyc: ok
    if p is not None:
        p.x += 10  # writes h.opair[0]
    p = q  # tpyc: ok
    p.x += 100  # writes q, not h.opair[0]
    first = h.opair[0]
    print("fn_opt_field", first.x if first is not None else -1, q.x, p.x, n)


# an Optional target declared in scope, re-pointed by the unpack
def optional_in_scope() -> None:
    t = (P(1), 5)
    p: P | None = None
    p, n = t  # tpyc: ok
    p.x += 10  # writes t[0]
    print("fn_opt_in_scope", t[0].x, p.x, n)


def main() -> None:
    rebind_after_unpack()
    repeated_target()
    owned_holder()
    loop_head()
    field_holder()
    optional_rebind((P(1), 5), P(2))
    Duo().run()
    optional_repeated((P(1), P(2)))
    optional_field_rebind()
    optional_in_scope()
