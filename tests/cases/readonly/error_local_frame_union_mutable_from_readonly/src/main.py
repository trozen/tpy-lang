# A readonly union into a union local declared mutable in a generator is
# refused; the remedy only drops the annotation, since a union local declared
# readonly is refused in a frame (BUGS.md#frame-union-local-copies).
from typing import Iterator

from tpy import int32, readonly


class A:
    def __init__(self, n: int32) -> None:
        self.n = n


class B:
    def __init__(self, n: int32) -> None:
        self.n = n


def g(ro_u: readonly[A | B]) -> Iterator[int32]:
    v: A | B = ro_u  # tpyc: error(/Cannot pass readonly\[A \| B\] as mutable A \| B in variable 'v' -- drop the annotation$/)
    yield 1
    yield v.n


for x in g(A(1)):
    print(x)
