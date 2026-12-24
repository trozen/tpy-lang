# An element an inner loop reads is copied, and a `@nocopy` one refused: also
# where that loop runs once, as here, since the rule does not count its steps
# (LANGUAGE_FEATURES.md, "List comprehensions").
from typing import Iterator
from tpy import int32, nocopy, Own


@nocopy
class P:
    n: int32

    def __init__(self, n: int32):
        self.n = n


def ps() -> Iterator[Own[P]]:
    yield P(1)
    yield P(2)


def main() -> None:
    rows = [[p for _ in range(1)] for p in ps()]  # tpyc: error(/cannot copy non-copyable type 'P'/)
    print(len(rows))


main()
