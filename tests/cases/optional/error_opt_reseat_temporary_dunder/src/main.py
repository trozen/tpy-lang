# A const source (a borrow-returning dunder over a temporary) into a mutable
# pointer local is refused (BUGS.md#ptr-local-mixed-const-reseat-rejects).
from tpy import int32, readonly


class Cell:
    value: int32

    def __init__(self, value: int32) -> None:
        self.value = value

    def __neg__(self) -> "readonly[Cell]":
        return self


def neg_tmp(a: Cell | None) -> int32:
    cur = a
    cur = -Cell(3)  # tpyc: error(/decl\.reseat_source/)
    return 0 if cur is None else cur.value


print(neg_tmp(None))
