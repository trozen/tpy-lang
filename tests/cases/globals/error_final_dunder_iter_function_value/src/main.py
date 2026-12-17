# A module-level `__iter__` declared to return an Iterator, as a value in a constant, gets
# the generator-as-callable refusal (BUGS.md#generator-at-callable-slot-unlowered).
from typing import Final, Iterator
from tpy import int32, Fn, Own


class Box:
    def __init__(self, v: int32) -> None:
        self.v = v


def __iter__(n: int32) -> Iterator[int32]:
    yield n


def consume(f: Fn[[int32], Iterator[int32]]) -> Own[Box]:
    return Box(1)


# The subject: the module-level `__iter__` as a value.
H: Final = hasattr(consume(__iter__), "v")  # tpyc: error(/'__iter__' cannot be passed as Fn\[\[int32\], Iterator\[int32\]\]: a generator cannot be passed as a callable yet/)
print(H)
