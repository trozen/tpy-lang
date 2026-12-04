# A class constant reads only the module Finals declared before the class:
# CPython has not bound LATER when the class body runs.
from typing import Final


class E:
    Z: Final = LATER  # tpyc: error(/class constant 'E.Z' requires a compile-time constant initializer/)


LATER: Final = 1
print(E.Z)
