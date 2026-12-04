# A ClassVar overriding a base's Final is refused also when the base is
# declared after the class deriving from it, as in base-first order.
from typing import ClassVar, Final


class Sub(Mid):
    N: ClassVar = 20  # tpyc: error(/cannot override Final class constant 'N' from base 'Mid'/)


class Mid:
    N: Final = 10


Sub.N += 1
print(Sub.N)
