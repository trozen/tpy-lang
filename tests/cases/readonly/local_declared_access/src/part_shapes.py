# The escape forms in the parameter's canonical spellings, over every shape,
# and the spellings the refusals name.
from typing import Protocol

from tpy import Own, Span, auto_readonly, copy, dynamic, int32, readonly
from tplib import Rc

from fixtures import A, find


class B:
    def __init__(self, n: int32) -> None:
        self.n = n


@dynamic
class HasN(Protocol):
    @readonly
    def get(self) -> int32: ...


class C:
    def __init__(self, n: int32) -> None:
        self.n = n

    @readonly
    def get(self) -> int32:
        return self.n


type Tree = int32 | list[Tree]


def make(c: bool) -> Own[A | None]:
    if c:
        return A(7)
    return None


def owned_rebind(ro: readonly[A], rl: readonly[list[int32]], n: int32,
                 c: bool) -> None:
    # owned sources, then a readonly rebind: the slot of an owned Optional
    # call, a record copy and a repeated list is pointed at const.
    e: readonly[A] | None = make(True)  # tpyc: ok
    r: readonly[A] = copy(ro)  # tpyc: ok
    ys: readonly[list[int32]] = [1] * n  # tpyc: ok
    if c:
        e = ro  # tpyc: ok
        r = ro  # tpyc: ok
        ys = rl  # tpyc: ok
    print("owned_rebind", e.n if e is not None else -1, r.n, len(ys))


def span_view(rl: readonly[list[int32]]) -> None:
    # span over a readonly list: the element is readonly.
    sp: Span[readonly[int32]] = rl  # tpyc: ok
    print("span", sp[0])


def remedies(rl: readonly[list[int32]], xs: list[int32], a: A,
             ro: readonly[A]) -> None:
    # The per-element spellings the refusals name bind: a span tuple (its
    # element is not read yet: BUGS.md#span-tuple-local-element-rejects), a
    # list tuple, a nested tuple (the outer tuple stores the inner one by
    # value, so its literal copies `a`, warned), and a copy of a readonly
    # literal element.
    st: tuple[Span[readonly[int32]], int32] = (rl, 1)  # tpyc: ok
    lt: tuple[readonly[list[int32]], int32] = (xs, 1)  # tpyc: ok
    nt: tuple[readonly[tuple[A, int32]], int32] = ((a, 1), 2)  # tpyc: warning(/copies A into owned storage \(tuple element 0\.0\)/)
    ct: tuple[A, int32] = (copy(ro), 1)  # tpyc: ok
    xs.append(5)
    ct[0].n += 1
    print("remedies", len(lt[0]), nt[0][0].n, ct[0].n, ro.n)


class Holder:
    def __init__(self, r: Own[Rc[A]]) -> None:
        self.r = r

    @auto_readonly
    def get_rc(self) -> Own[Rc[auto_readonly[A]]]:
        return self.r.clone()


def read_rc(r: Rc[readonly[A]]) -> int32:
    return r.get().n


def mk_ro_rc(m: Rc[A]) -> Own[readonly[Rc[A]]]:
    return m.clone()


# Owned readonly names call the const variant of a method set (`clone` of
# an @auto_readonly pair); each clone aliases `m`'s payload, which a later
# write through `m` shows.
def owned_receivers(m: Rc[A], mt: tuple[Holder, int32]) -> None:
    # an owned readonly local.
    r: readonly[Rc[A]] = m.clone()
    c1 = r.clone()  # tpyc: ok
    # moved through `q = r2` at r2's last use, then cloned.
    r2 = m.clone()
    q: readonly[Rc[A]] = r2
    c2 = q.clone()  # tpyc: ok
    # a borrowed readonly tuple's element.
    u: readonly[tuple[Holder, int32]] = mt
    c3 = u[0].get_rc()  # tpyc: ok
    # unannotated, readonly by its owned call result.
    w = mk_ro_rc(m)
    c4 = w.clone()  # tpyc: ok
    m.get().n += 1
    print("owned_recv", read_rc(c1), read_rc(c2), read_rc(c3), read_rc(c4))


def own_param_receiver(r: Own[readonly[Rc[A]]], m: Rc[A]) -> None:
    # an Own[readonly[...]] parameter: the callee's own storage.
    c = r.clone()  # tpyc: ok
    m.get().n += 1
    print("own_param_recv", read_rc(c))


def main() -> None:
    m = A(1)
    rl = [5]
    # union: a pointer variant over const alternatives.
    v: readonly[A | B] = m  # tpyc: ok
    m.n += 1
    if isinstance(v, A):
        print("union", v.n)
    # dynamic protocol.
    c = C(3)
    d: readonly[HasN] = c  # tpyc: ok
    c.n += 1
    print("dynproto", d.get())
    # list: a fresh empty list, then the caller's list.
    xs = [A(1)]
    ys: readonly[list[A]] = []  # tpyc: ok
    print("list", len(ys))
    ys = xs  # tpyc: ok
    xs.append(A(2))
    print("list", len(ys))
    # tuple: a tuple name aliases (no tuple literal: it would copy).
    mt = (m, 1)
    u: readonly[tuple[A, int32]] = mt  # tpyc: ok
    m.n += 1
    print("tuple", u[0].n, u[1])
    # value type: `readonly[int32]` is `int32`.
    k: readonly[int32] = 4  # tpyc: ok
    k += 1
    print("value", k)
    # Optional sources: a mutable lent Optional and an owned Optional.
    w: readonly[A] | None = find(xs)  # tpyc: ok
    xs[0].n += 10
    print("opt_src", w.n if w is not None else -1)
    e: readonly[A] | None = make(True)  # tpyc: ok
    print("own_opt", e.n if e is not None else -1)
    # recursive union: a list literal builds the value the readonly local holds.
    t: readonly[Tree] = [1, 2]  # tpyc: ok
    print("tree", isinstance(t, list))
    # recursive union over a list name: the wrapper copies the list, warned
    # as at the parameter declared so.
    tl: list[Tree] = [1, 2, 3]
    t2: readonly[Tree] = tl  # tpyc: warning(/copies list\[Tree\] into Tree variable 't2'/)
    if isinstance(t2, list):
        print("tree_copy", len(t2), len(tl))
    span_view(rl)
    # Optional readonly tuple: bound from a tuple name (a literal would copy).
    ot: readonly[tuple[A, int32]] | None = mt  # tpyc: ok
    m.n += 1
    print("opt_tuple", ot[0].n if ot is not None else -1)
    ro = A(2)
    remedies(rl, [1], A(4), ro)
    owned_rebind(ro, rl, 3, False)
    owned_rebind(ro, rl, 3, True)
    rc = Rc.new(A(10))
    owned_receivers(rc, (Holder(rc.clone()), 1))
    own_param_receiver(rc.clone(), rc)
