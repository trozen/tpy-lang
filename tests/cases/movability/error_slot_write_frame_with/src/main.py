# A `with` manager whose target is read after a later yield moves into the
# generator's frame: refused for a @nomove manager ("Movability").
from typing import Iterator

from tpy import int32, nomove


@nomove
class Counter:
    def __init__(self, start: int32):
        self.n = start

    def __enter__(self) -> "Counter":
        return self

    def __exit__(self, et, ev, tb) -> None:
        print("exit sees", self.n)


def steps(limit: int32) -> Iterator[int32]:
    with Counter(limit) as guard:  # tpyc: error(/cannot move a Counter into 'guard' here: Counter is not movable .marked @nomove./)
        guard.n += 1
    yield 1
    yield guard.n


def main() -> None:
    for v in steps(5):
        print(v)


main()
