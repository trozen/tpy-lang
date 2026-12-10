# The DEREF step: a `Ptr` converted to its record names the pointee, so the
# record local aliases it, and a `with` over a member of a pointee keeps no
# temporary's address.
from __future__ import annotations
from tpy import Own, Ptr, int32
from fixtures import A, H, ptr, aptr


class Outer:
    inner: H

    def __init__(self, n: int32) -> None:
        self.inner = H(n)


def mk(n: int32) -> Own[H]:
    return H(n)


def mk_outer(n: int32) -> Own[Outer]:
    return Outer(n)


def outer_ptr(o: Outer) -> Ptr[Outer]:
    return o


def first_ptr(t: tuple[H, int32]) -> Ptr[H]:
    return t[0]


class WA:
    pp: Ptr[A]

    def __init__(self, a: A) -> None:
        self.pp = a


class Guard:
    p: Ptr[A]

    def __init__(self, a: A) -> None:
        self.p = a

    def __enter__(self) -> A:
        return self.p

    def __exit__(self, exc_type: None, exc_val: None, exc_tb: None) -> None:
        pass


def deref_call(a: A) -> None:
    x: A = aptr(a)  # tpyc: ok
    x.n += 100
    print("deref call", x.n, a.n)


def deref_field(a: A) -> None:
    w = WA(a)
    x: A = w.pp  # tpyc: ok
    x.n += 100
    print("deref field", x.n, a.n)


def with_member(h: H) -> None:
    # The guard's argument is a member of the pointee, not of a temporary.
    with Guard(ptr(h).a) as x:  # tpyc: ok
        x.n += 1
    print("with member", x.n, h.a.n)


def temp_tuple_root() -> None:
    # A pointer into a temporary tuple's element is no pointee step: the
    # member lands in a slot of the declaration's own.
    o = first_ptr((mk(3), 1)).o  # tpyc: ok
    if o is not None:
        o.n += 1
        print("temp tuple root", o.n)


def temp_chain_root() -> None:
    # Likewise a member reached through a pointer into a temporary further
    # down the receiver chain.
    o = outer_ptr(mk_outer(4)).inner.o  # tpyc: ok
    if o is not None:
        o.n += 1
        print("temp chain root", o.n)


def main() -> None:
    temp_tuple_root()
    temp_chain_root()
    a = A(1)
    deref_call(a)
    deref_field(a)
    with_member(H(1))
