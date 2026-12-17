# In a generator, a union local declared readonly is refused: its frame field
# would copy the object (BUGS.md#frame-union-local-copies).
from typing import Iterator

from tpy import int32, readonly


class A:
    def __init__(self, n: int32) -> None:
        self.n = n


class B:
    def __init__(self, n: int32) -> None:
        self.n = n


def gen(m: A) -> Iterator[int32]:
    v: readonly[A | B] = m  # tpyc: error(/A union local declared 'readonly\[A \| B\]' is not supported in a generator or coroutine yet/)
    yield 0
    if isinstance(v, A):
        yield v.n


print(list(gen(A(1))))
