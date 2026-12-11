# A non-Final ClassVar read through a subclass is refused as through its
# own class (LANGUAGE_FEATURES "Default parameter and field values").
from typing import ClassVar
from tpy import int32


class B:
    K: ClassVar[int32] = 4


class Sub(B):
    pass


def f(x: int32 = Sub.K) -> int32:  # tpyc: error(/reads 'Sub.K', a class variable; declare it 'K: Final = \.\.\.'/)
    return x


def main() -> None:
    print(f())


main()
