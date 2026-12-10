# A pointer step off a pointer step (`wptr(w).pp.a`) names the outer
# pointee's storage, and a member read through a lent pointer borrows what
# the call's operands lend, as its reference twin `ref(h).a` does.
from __future__ import annotations
from tpy import Ptr, int32
from fixtures import A, H, W, ptr, on


class K:
    h: H

    def __init__(self, n: int32) -> None:
        self.h = H(n)


class W2:
    pw: Ptr[W]

    def __init__(self, w: W) -> None:
        self.pw = w


class WRepo:
    w1: W
    w2: W

    def __init__(self, h1: H, h2: H) -> None:
        self.w1 = W(h1)
        self.w2 = W(h2)

    def find(self, k: int32) -> W | None:
        if k == 1:
            return self.w1
        return self.w2


def wptr(w: W) -> Ptr[W]:
    return w


def get_w2(w: W2) -> W2:
    return w


def chain_call(h: H) -> None:
    # The `Ptr` field read off a pointer call result lives in the pointee.
    w = W(h)
    b = wptr(w).pp.a  # tpyc: ok
    b.n += 10
    print("chain call", b.n, h.a.n)


def chain_local(h: H) -> None:
    # Its twin through a named wrapper.
    w = W(h)
    b = w.pp.a  # tpyc: ok
    b.n += 10
    print("chain local", b.n, h.a.n)


def loan_call(h: H) -> None:
    o = ptr(h).o
    if o is not None:
        print("loan call", o.n)
    # `o` borrows `h.o` through the pointer: replacing it is flagged, as
    # for the direct twin below.
    h.o = A(50)  # tpyc: warning(/while borrowed/)


def loan_direct(h: H) -> None:
    o = h.o
    if o is not None:
        print("loan direct", o.n)
    h.o = A(60)  # tpyc: warning(/while borrowed/)


def loan_call_field(h: H) -> None:
    a = ptr(h).a
    print("loan call field", a.n)
    # The same for a plain member.
    h.a = A(70)  # tpyc: warning(/while borrowed/)


def loan_elem(hs: list[H]) -> None:
    a = ptr(hs[0]).a
    print("loan elem", a.n)
    # Borrowed as `hs[0].a` is: shrinking the list is flagged.
    hs.clear()  # tpyc: warning(/Mutation of 'hs' while borrowed/)


def loan_holder_field(k: K) -> None:
    a = ptr(k.h).a
    print("loan holder field", a.n)
    # Borrowed as `k.h.a` is.
    k.h = H(9)  # tpyc: warning(/Mutation of 'k.h' while borrowed/)


def loan_select(g: H, h: H, c: bool) -> None:
    a = (ptr(g) if c else ptr(h)).a
    print("loan select", a.n)
    # Either arm's operand lends, as for `(g if c else h).a`.
    h.a = A(80)  # tpyc: warning(/Mutation of 'h' while borrowed/)


def chain_select(w1: W, w2: W, c: bool) -> None:
    # A `Ptr` field off a select of pointers: a member of its pointee.
    o = (wptr(w1) if c else wptr(w2)).pp.o  # tpyc: ok
    if o is not None:
        o.n += 5
    a = (wptr(w1) if c else wptr(w2)).pp.a  # tpyc: ok
    a.n += 5


def chain_ref_call(w: W2) -> None:
    # `Ptr` fields chained off a borrow-returning call.
    o = get_w2(w).pw.pp.o  # tpyc: ok
    if o is not None:
        o.n += 6


def chain_opt_select(r: WRepo, c: bool) -> None:
    # A `Ptr` field off the None-checked select of lent Optionals.
    o = (r.find(1) if c else r.find(2)).pp.o  # tpyc: warning(/None access/)
    if o is not None:
        o.n += 7


def main() -> None:
    hs = [H(4)]
    loan_elem(hs)
    k = K(5)
    loan_holder_field(k)
    loan_select(H(1), H(2), False)
    g = H(10)
    h2 = H(20)
    chain_select(W(g), W(h2), False)
    print("chain select", on(g), on(h2), h2.a.n)
    w = W(h2)
    chain_ref_call(W2(w))
    print("chain ref call", on(h2))
    chain_opt_select(WRepo(g, h2), True)
    print("chain opt select", on(g), on(h2))
    h = H(1)
    chain_call(h)
    chain_local(h)
    loan_call(h)
    loan_direct(h)
    loan_call_field(h)
    print("loan after", h.o.n if h.o is not None else -1, h.a.n)
