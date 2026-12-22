# A generator local bound by `:=` lives in the frame: refused for a @nomove
# value (LANGUAGE_FEATURES "Movability").
from typing import Iterator
from tpy import int32, nomove


@nomove
class P:
    def __init__(self, n: int32) -> None:
        self.n = n


def gen() -> Iterator[int32]:
    if (w := P(5)).n > 0:  # tpyc: error(/cannot move a P into 'w' here: P is not movable .marked @nomove./)
        yield w.n


def main() -> None:
    for v in gen():
        print(v)


main()
