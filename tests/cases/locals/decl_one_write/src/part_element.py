# Elements of a borrow tuple (a tuple of names holds pointers): a reference
# local binds the object the element points at, a pointer local the pointer.
from __future__ import annotations
from tpy import int32
from fixtures import P


def ref_elem(a: P, b: P) -> None:
    # A reference local over a pointer element.
    t = (a, b)
    y = t[1]  # tpyc: ok
    y.n += 7
    print("ref_elem", a.n, b.n)


def ptr_elem(a: P, b: P, d: dict[str, P]) -> None:
    # Pointer locals over a pointer element and a dict element, reassigned.
    t = (a, b)
    y = t[1]  # tpyc: ok
    y.n += 7
    y = a
    y.n += 1
    z = d["k"]  # tpyc: ok
    z.n += 3
    z = b
    print("ptr_elem", a.n, b.n, d["k"].n)


def main() -> None:
    ref_elem(P(1), P(2))
    ptr_elem(P(1), P(2), {"k": P(5)})
