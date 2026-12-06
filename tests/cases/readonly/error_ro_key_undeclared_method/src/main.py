# A key lambda over a readonly list takes each element readonly: calling a
# method not declared readonly on it is refused, as in a `for` over the list.
from tpy import readonly


class P:
    v: int

    def __init__(self, v: int) -> None:
        self.v = v

    def score(self) -> int:
        return self.v * 2


def best(ps: readonly[list[P]]) -> int:
    m = max(ps, key=lambda p: p.score())  # tpyc: error(/Cannot call non-readonly method 'score' on readonly reference/)
    return m.v


def main() -> None:
    print(best([P(3), P(7)]))


main()
