# A generator local lives in the frame, so its value moves there: refused for
# a @nomove value (LANGUAGE_FEATURES "Movability").
from typing import Iterator
from tpy import int32, Own, nomove


@nomove
class P:
    def __init__(self, n: int32) -> None:
        self.n = n


def make(n: int32) -> Own[P]:
    return P(n)


def gen() -> Iterator[int32]:
    q = make(6)  # tpyc: error(/cannot move a P into 'q' here: P is not movable .marked @nomove./)
    yield q.n


def main() -> None:
    for v in gen():
        print(v)


main()
