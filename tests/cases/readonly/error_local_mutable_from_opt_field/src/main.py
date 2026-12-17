# A field's `Optional[readonly[A]]` bound to a local declared mutable is
# refused with the readonly remedy, as `readonly[A] | None` is.
from typing import Optional

from tpy import Own, int32, readonly


class A:
    def __init__(self, n: int32) -> None:
        self.n = n


class H:
    x: Optional[readonly[A]]

    def __init__(self, a: Own[A]) -> None:
        self.x = a


def f(h: H) -> None:
    m: A | None = h.x  # tpyc: error(/Cannot pass readonly\[A \| None\] as mutable A \| None in variable 'm' -- declare it 'readonly\[A\] \| None' or drop the annotation/)
    if m is not None:
        m.n = 9


f(H(A(1)))
