# An operator dunder of a class with an `N: int` parameter binds the class's
# arguments once: a receiver `Table[B, int32, 3]` gives `A` the caller's `B`,
# never the class's own `B` (int32) a second substitution would.
from typing import Self

from tpy import Own, int32, readonly


class Cell[T]:
    def __init__(self, value: T) -> None:
        # An open `T` may be a reference type, which the field would copy.
        self.value = value  # tpyc: warning(/may copy T into field/)


class Table[A, B, N: int]:
    n: int32

    def __init__(self, value: A) -> None:
        # An open `A` may be a reference type, which the field would copy.
        self.value = value  # tpyc: warning(/may copy A into field/)
        self.n = 4

    @readonly(False)
    def __add__(self, k: int32) -> Own[Cell[A]]:
        return Cell(self.value)

    def __sub__(self, other: Cell[A]) -> int32:
        return N

    # Reflected: `other + table` reaches it, its operand a `Cell[A]`.
    def __radd__(self, other: Cell[A]) -> int32:
        return N + 1

    # In place: `table += other` reaches it, its operand a `Cell[A]`.
    def __iadd__(self, other: Cell[A]) -> Self:
        self.n += N
        return self


def use[B](table: Table[B, int32, 3], other: Cell[B]) -> None:
    # The result is a `Cell[B]`, as the explicit `table.__add__(1)` is.
    result: Cell[B] = table + 1  # tpyc: ok
    # The operand parameter is a `Cell[B]` too.
    diff = table - other  # tpyc: ok
    # The reflected operator's operand is a `Cell[B]` as well.
    reflected = other + table  # tpyc: ok
    print("operator", diff, reflected, result.value == table.value)
    # Mutated after the operators: the result holds a value of its own, the
    # operand is the caller's object. An open `B` may be a reference type,
    # which each field store would copy.
    result.value = other.value  # tpyc: warning(/may copy B into field/)
    other.value = table.value  # tpyc: warning(/may copy B into field/)
    print("operator", result.value == other.value, other.value == table.value)
    # The in-place operator's operand is a `Cell[B]` too, the receiver the
    # caller's object.
    table += other  # tpyc: ok
    print("operator inplace", table.n)


def main() -> None:
    table = Table[str, int32, 3]("abc")
    other = Cell("x")
    use(table, other)
    print("operator caller", table.value, other.value, table.n)
