# A member read through a non-owning pointer (`ptr(h).o`, `w.pp.o`) aliases
# the pointee's storage, as in CPython; variants live in the part_* modules.
from __future__ import annotations
from tpy import int32
from fixtures import A, H, W, Repo, Bag, ptr, on
import part_positions
import part_deref
import part_generic
import part_walrus
import part_nested
import part_selects
import part_readonly
import part_chain


def recv_plain(h: H) -> None:
    # A member through a `Ptr`-returning call.
    o = ptr(h).o  # tpyc: ok
    if o is not None:
        o.n += 100
    print("fn plain", on(h))


def recv_wrapper(h: H) -> None:
    # A member through a `Ptr` field of a wrapper local.
    w = W(h)
    o = w.pp.o  # tpyc: ok
    if o is not None:
        o.n += 10
    print("fn wrapper", on(h))


def recv_select(h: H, g: H, c: bool) -> None:
    # A member through a select of pointers.
    o = (ptr(g) if c else ptr(h)).o  # tpyc: ok
    if o is not None:
        o.n += 10
    print("fn select", on(h), on(g))


def recv_find_select(r: Repo, c: bool) -> None:
    # A select of lent Optional pointers, None-checked as one receiver.
    o = (r.find(1) if c else r.find(2)).o  # tpyc: warning(/None access/)
    if o is not None:
        o.n += 100
    print("fn find_select", on(r.h1), on(r.h2))


def recv_opt_select(q: H | None, r: Repo, c: bool) -> None:
    # An Optional-pointer select with a parameter arm.
    o = (q if c else r.find(2)).o  # tpyc: warning(/None access/)
    if o is not None:
        o.n += 1000
    print("fn opt_select", on(r.h2))


def ret_member(h: H) -> A | None:
    # A returned member through a pointer aliases the pointee's member.
    return ptr(h).o  # tpyc: ok


def recv_getitem(h: H, b: Bag) -> None:
    # A member through a `Ptr`-returning `__getitem__`.
    o = b[0].o  # tpyc: ok
    if o is not None:
        o.n += 7
    print("fn getitem", on(h))


# Module level: a member of a pointee is shared, not copied.
GH = H(5)
GA = ptr(GH).a  # tpyc: ok
GA.n += 1
print("module member", GH.a.n)

# Module level: an Optional-pointer select, None-checked as one receiver.
MR = Repo()
mc = MR.h1.a.n > 0
MO = (MR.find(1) if mc else MR.find(2)).o  # tpyc: warning(/None access/)
if MO is not None:
    MO.n += 5
print("module select", on(MR.h1), on(MR.h2))

# An Optional-pointer select with a module-global arm.
G: H | None = H(7)


def recv_global_arm(q: H | None, c: bool) -> None:
    o = (G if c else q).o  # tpyc: warning(/None access/)
    if o is not None:
        o.n += 100
    print("fn global_arm", G.o.n if G is not None and G.o is not None else -1)


def global_plain(q: H | None, c: bool) -> int32:
    # A module-global arm of a plain declaration reads its pointer bare.
    p = G if c else q  # tpyc: ok
    if p is not None:
        p.a.n += 1
        return p.a.n
    return -1


def global_walrus(q: H | None, c: bool) -> int32:
    if (p := (G if c else q)) is not None:  # tpyc: ok
        p.a.n += 1
        return p.a.n
    return -1


def global_nested(q: H | None, c: bool, d: bool) -> int32:
    o = (G if c else (q if d else None)).o  # tpyc: warning(/None access/)
    return o.n if o is not None else -1


def main() -> None:
    h = H(1)
    g = H(2)
    recv_plain(h)
    recv_wrapper(h)
    recv_select(h, g, False)
    recv_select(h, g, True)
    r = Repo()
    recv_find_select(r, True)
    recv_find_select(r, False)
    recv_opt_select(r.h1, r, False)
    recv_getitem(h, Bag(h))
    ro = ret_member(h)
    if ro is not None:
        ro.n += 1
    print("fn return", on(h))
    recv_global_arm(H(3), True)
    q = H(3)
    print("global plain", global_plain(q, True), global_plain(q, False))
    print("global walrus", global_walrus(q, True), global_walrus(q, False))
    print("global nested", global_nested(q, False, True),
          global_nested(q, True, False))
    part_positions.main()
    part_deref.main()
    part_generic.main()
    part_walrus.main()
    part_nested.main()
    part_selects.main()
    part_readonly.main()
    part_chain.main()


main()
