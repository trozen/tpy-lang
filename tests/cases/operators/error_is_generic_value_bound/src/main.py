# `is` on a type parameter bounded `ValueType` is refused as at its concrete
# twin: a value type has no identity (stricter by design:
# docs/LANGUAGE_FEATURES.md, Operators / Comparison).
from tpy import ValueType


def same[T: ValueType](a: T, b: T) -> bool:
    return a is b  # tpyc: error(/'T' is a value type and has no identity; use '=='/)


print(same(1, 2))
