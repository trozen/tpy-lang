# A class constant may not reach an operator dunder declared to return an Iterator,
# even in a hasattr receiver (BUGS.md#constant-hasattr-iterator-call-refused).
from typing import ClassVar, Iterator
from tpy import int32, Own


class Box:
    def __init__(self, v: int32) -> None:
        self.v = v

    def __add__(self, o: "Box") -> Iterator[int32]:
        yield self.v + o.v


def consume(it: Iterator[int32]) -> Own[Box]:
    return Box(1)


class D:
    H: ClassVar[bool] = hasattr(consume(Box(1) + Box(2)), "v")  # tpyc: error(/class constant 'D.H' requires a compile-time constant/)


print(D.H)
