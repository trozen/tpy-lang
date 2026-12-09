# Control: a ClassVar is no Final -- its explicit argument keeps the
# snapshot that reads it before a sibling argument rebinds it.
from typing import ClassVar, Final
from tpy import Own, int32


class Counts:
    fixed: Final[int32] = 4
    current: ClassVar[int32] = 7


def bump() -> int32:
    Counts.current = 9
    return 0


def first[T](x: Own[T], y: int32) -> Own[T]:
    return x


def main() -> None:
    print("classvar", first(Counts.current, bump()), Counts.current)  # tpyc: ok
    print("classvar-final", first(Counts.fixed, bump()))  # tpyc: ok
