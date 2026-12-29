# A dunder returning an operand lends it `readonly[...]`: binding it to a
# local declared mutable is refused.
from tpy import int32, readonly


class Cell:
    def __init__(self, n: int32) -> None:
        self.n = n

    def __add__(self, other: "Cell") -> "readonly[Cell]":
        return self if self.n >= other.n else other


def main() -> None:
    a = Cell(1)
    b = Cell(2)
    p: Cell | None = a + b  # tpyc: error(/Cannot pass readonly\[Cell\] as mutable Cell \| None in variable 'p' -- declare it 'readonly\[Cell\] \| None' or drop the annotation/)
    if p is not None:
        print(p.n)


main()
