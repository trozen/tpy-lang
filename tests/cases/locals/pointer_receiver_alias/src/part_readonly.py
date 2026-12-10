# Readonly receivers: a member read through a `Ptr[readonly[H]]`, a
# `readonly[H] | None` select arm, and an Optional member of a readonly
# holder (`o = h.o` off `h: readonly[H]`, a const borrow) with its
# reassignment twin.
from __future__ import annotations
from tpy import Ptr, int32, readonly
from fixtures import H, Repo, on


def rptr(h: readonly[H]) -> Ptr[readonly[H]]:
    return h


def ro_ptr(h: H) -> int32:
    # A member through a readonly pointer: a const alias, read only.
    o = rptr(h).o  # tpyc: ok
    return o.n if o is not None else -1


def ro_select(q: readonly[H] | None, r: Repo, c: bool) -> int32:
    o = (q if c else r.find(2)).o  # tpyc: warning(/None access/)
    return o.n if o is not None else -1


def ro_holder(h: readonly[H], g: H) -> int32:  # tpyc: mir(covered)
    # The holder's Optional member binds a const pointer to it.
    o = h.o  # tpyc: ok
    g.a.n += 1
    return o.n if o is not None else -1


# MIR does not cover the reseat yet (BUGS.md#readonly-holder-opt-reseat-uncovered).
def ro_holder_reseat(h: readonly[H], k: readonly[H]) -> int32:  # tpyc: mir(uncovered /optional destination type mismatch/)
    o = h.o
    o = k.o  # tpyc: ok
    return o.n if o is not None else -1


def main() -> None:
    h = H(4)
    print("ro ptr", ro_ptr(h))
    r = Repo()
    print("ro select", ro_select(h, r, True), ro_select(h, r, False))
    print("ro holder", ro_holder(h, h), on(h))
    print("ro holder reseat", ro_holder_reseat(h, H(6)))
