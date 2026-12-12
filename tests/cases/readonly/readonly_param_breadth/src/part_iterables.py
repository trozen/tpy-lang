# The library's iteration helpers are `@readonly` bindings, so they take a
# readonly list as they take a mutable one; the elements come back in the
# list's own storage (`zip` pairs each element with itself).
from tpy import readonly, int32


class Cell:
    def __init__(self, v: int32) -> None:
        self.v = v


def combine(cells: readonly[list[Cell]], names: readonly[list[str]]) -> None:
    pairs = [i * c.v for i, c in enumerate(cells)]  # tpyc: ok
    same = [a is b for a, b in zip(cells, cells)]  # tpyc: ok
    total = sum(c.v for c in cells)  # tpyc: ok
    joined = ",".join(names)  # tpyc: ok
    # `sorted` builds a new list, so the elements are copied, warned.
    ordered = sorted(cells, key=lambda c: -c.v)  # tpyc: warning(/copies Cell elements; use copy_iter\(\)/)
    print("combinators", pairs, same, total, joined, [c.v for c in ordered])


def main() -> None:
    cells = [Cell(1), Cell(2), Cell(3)]
    combine(cells, ["a", "b"])
    cells[0].v = 10
    combine(cells, ["c"])
