# A Final redeclaring a base's ClassVar is refused also when the base is
# declared after the class deriving from it, as in base-first order.
from typing import ClassVar, Final


class Sub(Mid):
    N: Final = 20  # tpyc: error(/cannot redeclare ClassVar 'N' from base 'Mid' as Final/)


class Mid:
    N: ClassVar = 10


print(Sub.N)
