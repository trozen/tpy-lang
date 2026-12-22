# A generic generator's loop variable over owned @nomove elements moves into
# the frame: refused at the loop, naming the instantiation ("Movability").
from typing import Iterable, Iterator
from tpy import int32, Own, nomove


@nomove
class P:
    def __init__(self, n: int32) -> None:
        self.n = n


def ps() -> Iterator[Own[P]]:
    yield P(1)
    yield P(2)


def each[T](xs: Iterable[Own[T]]) -> Iterator[int32]:
    for p in xs:  # tpyc: error(/cannot move a P into 'p' here: at .each.P.. .called at main.py:24/)
        yield 1


def main() -> None:
    for v in each(ps()):
        print(v)


main()
