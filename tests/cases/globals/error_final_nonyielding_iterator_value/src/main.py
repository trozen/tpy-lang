# A non-yielding Iterator-declared function as a value in a constant: the constant reports
# first, as for a generator (BUGS.md#generator-at-callable-slot-unlowered).
from typing import Final, Iterator
from tpy import int32, Fn, Own


class Box:
    def __init__(self, v: int32) -> None:
        self.v = v


def it(n: int32) -> Iterator[int32]:
    return iter([n])


def consume(f: Fn[[int32], Iterator[int32]]) -> Own[Box]:
    return Box(1)


# The subject: the non-yielding `it` as a value in a hasattr receiver.
H: Final = hasattr(consume(it), "v")  # tpyc: error(/'it' cannot be passed as Fn\[\[int32\], Iterator\[int32\]\]: a generator cannot be passed as a callable yet/)
print(H)
