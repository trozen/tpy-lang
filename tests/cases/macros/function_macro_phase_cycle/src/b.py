# Import-cycle peer of `a`: reads a's alias, enum and annotated global,
# and emits a record from a body builder that `a` reads.
from typing import Iterator
from tpy import int32, pure


# Defined above `import a`, which imports them back by name.
class GenSeq:
    ns: list[int32]

    def __init__(self) -> None:
        self.ns = [1, 2]

    @pure
    def __iter__(self) -> Iterator[int32]:
        for n in self.ns:
            yield n


class PlainSeq:
    ns: list[int32]

    def __init__(self) -> None:
        self.ns = [3, 4]

    @pure
    def __iter__(self) -> Iterator[int32]:
        return iter(self.ns)


import a
from a import Color, Num
from cyclemac import MakeExported, yield_pair


def scale(n: int32) -> Num:
    return n * 10


def peer_values() -> Num:
    c = Color.GREEN
    return scale(c.value) + a.limit


def make() -> int32:
    r = a.Reordered("peer")
    return r.a + r.b


class Written:
    x: int32

    def __init__(self, x: int32) -> None:
        self.x = x


def emit() -> int32:
    # Emits `Exported` and `exported_fn` as module declarations of `b`.
    m = MakeExported()
    r = m.finish()
    return r


# Made a generator by its macro inside the cycle.
@yield_pair
def pair() -> Iterator[int32]:  # tpyc: ok
    pass
