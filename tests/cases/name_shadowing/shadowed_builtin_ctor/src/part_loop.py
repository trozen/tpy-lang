# A loop variable named `list` shadows the builtin: `list()` at an
# annotated slot in the loop body calls the current maker; each call's
# list is fresh and mutated after the boundary.
from tpy import Own, int32


class Maker:
    def __init__(self, n: int32) -> None:
        self.n = n

    def __call__(self) -> Own[list[int32]]:
        return [self.n]


def total() -> int32:
    t = 0
    for list in [Maker(4), Maker(5)]:
        xs: list[int32] = list()  # tpyc: ok
        xs.append(1)
        t += xs[0] + len(xs)
    return t


def main() -> None:
    print("loop:", total())
