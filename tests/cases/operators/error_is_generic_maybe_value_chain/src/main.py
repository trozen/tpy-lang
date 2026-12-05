# `is` on a `U: T` chain ending at a bound that admits value types
# (`Hashable`) is refused, naming the parameter that holds that bound
# (stricter by design: docs/LANGUAGE_FEATURES.md, Operators / Comparison).
from tpy import Hashable


def same[T: Hashable, U: T](a: U, b: U) -> bool:
    return a is b  # tpyc: error(/the bound of 'T', 'Hashable', admits value types/)


print(same(1, 2))
