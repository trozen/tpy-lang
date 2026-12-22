# A generator's `with` target holding a by-value `__enter__()` result read
# after a yield moves into the frame: refused for @nomove ("Movability").
from typing import Iterator
from tpy import int32, Own, nomove


@nomove
class P:
    def __init__(self, n: int32) -> None:
        self.n = n


class Mgr:
    def __init__(self, n: int32) -> None:
        self.n = n

    def __enter__(self) -> Own[P]:
        return P(self.n)

    def __exit__(self, et, ev, tb) -> None:
        pass


def gen() -> Iterator[int32]:
    with Mgr(5) as p:  # tpyc: error(/cannot move a P into 'p' here: P is not movable .marked @nomove./)
        yield p.n


def main() -> None:
    for v in gen():
        print(v)


main()
