# A default is a compile-time constant (LANGUAGE_FEATURES "Default parameter
# and field values"): a non-Final ClassVar read through its class is refused.
from typing import ClassVar
from tpy import int32


class CV:
    V: ClassVar[int32] = 13


def fcv(x: int32 = CV.V) -> int32:  # tpyc: error(/reads 'CV.V', a class variable; declare it 'V: Final = \.\.\.'/)
    return x


def main() -> None:
    print(fcv())


main()
