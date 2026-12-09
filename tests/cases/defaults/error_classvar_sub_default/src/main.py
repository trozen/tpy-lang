# A non-Final ClassVar read through a subclass is refused as through its
# own class.
from typing import ClassVar
from tpy import int32


class B:
    K: ClassVar[int32] = 4


class Sub(B):
    pass


def f(x: int32 = Sub.K) -> int32:  # tpyc: error(/'Sub.K' is a class variable/)
    return x


def main() -> None:
    print(f())


main()
