# Every builtin whose comparison operator works has the comparison method too:
# `x.__gt__(2)`, `"cat".__contains__("a")`, a type parameter bounded by one.
from typing import Protocol, Self
from tpy import int32, int64, uint8, float32, readonly
import part_sorted
import part_text


class Gt(Protocol):
    @readonly
    def __gt__(self, o: Self) -> bool: ...


def top[T: Gt](a: T, b: T) -> bool:
    return a > b


def numbers(x: int32, y: int64, u: uint8, n: int, f: float, g: float32) -> None:
    print("int32", x.__ne__(2), x.__le__(3), x.__gt__(2), x.__ge__(4))
    print("int64", y.__ne__(2), y.__le__(3), y.__gt__(2), y.__ge__(4))
    print("uint8", u.__ne__(2), u.__le__(3), u.__gt__(2), u.__ge__(4))
    print("int", n.__ne__(2), n.__le__(3), n.__gt__(2), n.__ge__(4))
    print("float", f.__ne__(2.5), f.__le__(2.5), f.__gt__(2.5), f.__ge__(2.5))
    print("float32", g.__ne__(g), g.__le__(g), g.__gt__(g), g.__ge__(g))


def nested(b: bool, x: int32) -> None:
    # The call is one operand of the operator around it.
    print("nested", b == x.__ne__(2), b < x.__gt__(2), not x.__le__(2))
    print("bool", b.__eq__(x.__ne__(2)), b.__ne__(x.__gt__(2)))
    print("bool order", b.__lt__(True), b.__le__(False), b.__gt__(False),
          b.__ge__(True))


def nan(f: float) -> None:
    bad = f / f - f / f
    bad = bad * float("inf")
    print("nan", bad.__ne__(bad), bad.__le__(bad), bad.__gt__(bad),
          bad.__ge__(bad))


def bounds() -> None:
    print("bound", top(3, 2), top("a", "b"), top(1.5, 0.5), top(True, False))


class Same(int):  # tpyc: warning(/hides 'int.__eq__'/)
    def __eq__(self, o: int) -> bool:
        return True


def inherited(a: Same, b: Same) -> None:
    # `int`'s own method runs, which never asks `Same.__eq__`: the warning is
    # not needed (BUGS.md#builtin-dunder-arg-warning-false-positive).
    print("inherited", a.__ne__(b), a.__ne__(a), a.__le__(b), a.__gt__(b))  # tpyc: warning(/'Same' passed as 'int'/)


def sets(a: set[int32], b: set[int32]) -> None:
    # A set's orderings are the operators only: a subset test.
    print("set", a < b, a <= b, a > b, a >= b, a != b)


def main() -> None:
    numbers(3, 3, 3, 3, 2.5, 1.5)
    nested(True, 1)
    nested(False, 3)
    nan(1.0)
    bounds()
    inherited(Same(3), Same(4))
    sets({1}, {1, 2})
    part_text.main()
    part_sorted.main()


main()
