# A readonly record into a union local declared mutable is refused at the
# binding. (LANGUAGE_FEATURES "Readonly locals")
from tpy import int32, readonly


class Cell:
    def __init__(self, value: int32) -> None:
        self.value = value


class Other:
    def __init__(self, n: int32) -> None:
        self.n = n


def readonly_member(a: readonly[Cell]) -> int32:
    current: Cell | Other = a  # tpyc: error(/Cannot pass readonly\[Cell\] as mutable Cell \| Other in variable 'current' -- declare it 'readonly\[Cell \| Other\]' or drop the annotation/)
    if isinstance(current, Cell):
        return current.value
    return -1


print(readonly_member(Cell(1)))
