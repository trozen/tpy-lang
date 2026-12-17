# A generator function as a value in a constant gets the generator-as-callable refusal,
# as elsewhere (BUGS.md#generator-at-callable-slot-unlowered).
from typing import Final, Iterator
from tpy import int32, Fn, Own


class Box:
    def __init__(self, v: int32) -> None:
        self.v = v


def gen(n: int32) -> Iterator[int32]:
    yield n


def consume(f: Fn[[int32], Iterator[int32]]) -> Own[Box]:
    return Box(1)


# The subject: `gen` as a value in a hasattr receiver.
H: Final = hasattr(consume(gen), "v")  # tpyc: error(/'gen' cannot be passed as Fn\[\[int32\], Iterator\[int32\]\]: a generator cannot be passed as a callable yet/)
print(H)
