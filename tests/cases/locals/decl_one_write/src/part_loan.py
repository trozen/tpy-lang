# A local bound to a member of a container element holds a loan on that
# element, as `e = hs[0]` does: structural mutations of the container warn.
from __future__ import annotations
from tpy import int32
from fixtures import P


class Slot:
    p: P
    o: P | None

    def __init__(self, n: int32) -> None:
        self.p = P(n)
        self.o = P(n + 1)


def decl(hs: list[Slot]) -> None:
    # The declaration of an element's field; the warning fires after the
    # local's last use (BUGS.md#element-loan-warns-after-last-use).
    e = hs[0].p
    e.n += 1
    hs.append(Slot(9))  # tpyc: warning(/Mutation of 'hs' while borrowed \('append' may invalidate references\)/)
    print("loan_decl", hs[0].p.n)


def reseat(hs: list[Slot], d: P) -> None:
    # The reassignment twin, warned the same way.
    r = d
    r = hs[0].p
    r.n += 2
    hs.append(Slot(9))  # tpyc: warning(/Mutation of 'hs' while borrowed \('append' may invalidate references\)/)
    print("loan_reseat", hs[0].p.n, d.n)


def opt_field(hs: list[Slot]) -> None:
    # An element's Optional field, warned after its last use too.
    q = hs[0].o
    if q is not None:
        q.n += 3
    hs.append(Slot(9))  # tpyc: warning(/Mutation of 'hs' while borrowed \('append' may invalidate references\)/)
    o = hs[0].o
    if o is not None:
        print("loan_opt", o.n)


def kept(hs: list[Slot]) -> None:
    # Deleting a LATER element keeps the bound element, so this warning is
    # a false positive: the check is index-blind
    # (BUGS.md#del-after-borrowed-element-warns).
    e = hs[0].p
    del hs[1]  # tpyc: warning(/Mutation of 'hs' while borrowed/)
    e.n += 4
    print("loan_kept", hs[0].p.n, len(hs))


def element_store(hs: list[Slot], d: dict[str, Slot]) -> None:
    # Replacing the element the bound member lives in clobbers the element
    # loan, in a list and in a dict; a store into the member itself does
    # not warn yet (BUGS.md#element-member-binding-unguarded-mutations).
    # Both warnings fire after the local's last use, as above.
    e = hs[0].p
    e.n += 1
    hs[0] = Slot(8)  # tpyc: warning(/Mutation of 'hs\[...\]' while borrowed \(element assignment may invalidate references\)/)
    f = d["k"].p
    f.n += 1
    d["k"] = Slot(9)  # tpyc: warning(/Mutation of 'd\[...\]' while borrowed \(element assignment may invalidate references\)/)
    print("loan_element_store", hs[0].p.n, d["k"].p.n)


def nested(hss: list[list[Slot]]) -> None:
    # A member of an element of an inner list: growing the inner list warns
    # (after the local's last use, as above).
    e = hss[0][0].p
    e.n += 1
    hss[0].append(Slot(3))  # tpyc: warning(/Mutation of 'hss\[...\]' while borrowed \('append' may invalidate references\)/)
    print("loan_nested", hss[0][0].p.n)


def select_arm(hs: list[Slot], c: bool) -> None:
    # A select of two elements' members holds the element loan of each arm
    # (warned after the local's last use, as above).
    e = (hs[0] if c else hs[1]).p
    e.n += 1
    hs.append(Slot(4))  # tpyc: warning(/Mutation of 'hs' while borrowed/)
    print("loan_select_arm", hs[0].p.n)


def main() -> None:
    decl([Slot(1)])
    reseat([Slot(1)], P(0))
    opt_field([Slot(1)])
    kept([Slot(1), Slot(2)])
    element_store([Slot(1)], {"k": Slot(1)})
    nested([[Slot(1)]])
    select_arm([Slot(1), Slot(2)], True)
