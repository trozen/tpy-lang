# A generator expression in a constant is refused at the constant, located
# (LANGUAGE_FEATURES.md "Final Constants": a compile-time constant initializer).
from typing import Final
from tpy import int32

X: Final[int32] = sum(i for i in range(3))  # tpyc: error(/Final variable 'X' requires a compile-time constant initializer/)
print(X)
