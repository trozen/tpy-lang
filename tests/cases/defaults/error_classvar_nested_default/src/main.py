# A non-Final ClassVar of a nested class read through its path is refused
# (LANGUAGE_FEATURES "Default parameter and field values").
from typing import ClassVar
from tpy import int32


class Outer:
    class Inner:
        J: ClassVar[int32] = 5


def f(x: int32 = Outer.Inner.J) -> int32:  # tpyc: error(/reads 'Outer.Inner.J', a class variable; declare it 'J: Final = \.\.\.'/)
    return x


def main() -> None:
    print(f())


main()
