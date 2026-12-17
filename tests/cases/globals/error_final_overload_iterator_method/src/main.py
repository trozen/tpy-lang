# A constant may not call a method declared to return an Iterator, an overloaded
# `__iter__` included (BUGS.md#constant-hasattr-iterator-call-refused).
from typing import Final, Iterator
from tpy import int32, Own, dispatch


class Box:
    def __init__(self) -> None:
        pass

    @dispatch
    def __iter__(self) -> Iterator[int32]:
        yield 1

    @dispatch
    def __iter__(self, n: int32, m: int32 = 3) -> Iterator[int32]:
        yield n


class R:
    def __init__(self, v: int32) -> None:
        self.v = v


def consume(it: Iterator[int32]) -> Own[R]:
    return R(1)


# The subject: the explicit overloaded call in a hasattr receiver.
H: Final = hasattr(consume(Box().__iter__(1)), "v")  # tpyc: error(/Final variable 'H' requires a compile-time constant initializer/)
print(H)
