# The six comparison operators over pairs of types: every result as CPython's,
# whichever type of the pair has a method for it.
from enum import Enum, IntEnum
from tpy import int32, int64, uint8
import part_bodies
import part_containers
import part_numbers
import part_numbers_wide
import part_text


class Level(IntEnum):
    LOW = 1
    HIGH = 2


class Color(Enum):
    RED = 1
    BLUE = 2


def nan(f: float, n: int32) -> None:
    bad = float("nan")
    print("nan", bad == bad, bad != bad, bad < f, bad <= f, bad > f, bad >= f)
    print("nan int", bad == n, bad != n, n < bad, n >= bad)


def literals(x: int32, u: uint8, f: float, n: int) -> None:
    print("int32 literal", x == 3, x != 3, x > -1, 3 <= x, 300 > x)
    print("uint8 literal", u > 1, 2 >= u)
    print("float literal", f == 2, f > 1, 1.5 <= f)
    print("int literal", n > 1, n <= 1, 5 == n)


def enums(a: Level, b: Level, c: Color, n: int32) -> None:
    print("IntEnum", a == b, a != b, a < b, a <= b, a > b, a >= b)
    print("IntEnum int", a == n, a != 1, n >= a, a > 1)
    print("Enum", c == Color.RED, c != Color.RED, c is Color.RED)


def bools(b: bool, c: bool) -> None:
    # `b >= False` is always true, which a strict clang build refuses.
    print("bool", b == True, b != False, b < True, b >= c, b is True)


def optionals(a: int32 | None, n: int, m: int32) -> None:
    ne = a != n  # int32 | None against int
    eq = a == m
    print("optional", ne, eq)
    if a is not None:
        print("narrowed", a < m, a >= m, a > n)


def tuples(a: tuple[int32, str], b: tuple[int64, str]) -> None:
    print("tuple", a == b, a != b, a < b, a <= b, a > b, a >= b)


def main() -> None:
    nan(1.0, 1)
    literals(3, 2, 2.0, 5)
    enums(Level.LOW, Level.HIGH, Color.RED, 1)
    bools(True, False)
    optionals(1, 1, 2)
    optionals(None, 1, 2)
    tuples((1, "a"), (1, "b"))
    part_numbers.main()
    part_numbers_wide.main()
    part_text.main()
    part_containers.main()
    part_bodies.main()


main()
