# A constant may not call a user function declared to return an Iterator, even in a
# hasattr receiver (BUGS.md#constant-hasattr-iterator-call-refused).
from typing import Final, Iterator
from tpy import int32, Own


class Box:
    def __init__(self, v: int32) -> None:
        self.v = v


def gen() -> Iterator[int32]:
    yield 1


def consume(it: Iterator[int32]) -> Own[Box]:
    return Box(1)


H: Final = hasattr(consume(gen()), "v")  # tpyc: error(/Final variable 'H' requires a compile-time constant/)
print(H)
