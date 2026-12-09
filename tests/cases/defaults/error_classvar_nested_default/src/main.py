# A non-Final ClassVar of a nested class read through its path is refused.
from typing import ClassVar
from tpy import int32


class Outer:
    class Inner:
        J: ClassVar[int32] = 5


def f(x: int32 = Outer.Inner.J) -> int32:  # tpyc: error(/'Outer.Inner.J' is a class variable/)
    return x


def main() -> None:
    print(f())


main()
