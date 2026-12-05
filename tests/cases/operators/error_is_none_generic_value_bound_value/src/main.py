# `x is None` on a `ValueType`-bounded `T` outside a test is refused as in
# one: None is itself a value type, so the bound does not exclude it
# (stricter by design: docs/LANGUAGE_FEATURES.md, Operators / Comparison).
from tpy import ValueType


def is_none[T: ValueType](x: T) -> bool:
    return x is None  # tpyc: error(/'x' is a 'T', which may be None at some instantiations/)


print(is_none(1))
