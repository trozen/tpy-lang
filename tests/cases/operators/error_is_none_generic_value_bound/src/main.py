# `x is None` on a type parameter bounded `ValueType` is refused, even as a
# test: None is itself a value type, so the bound does not exclude it
# (stricter by design: docs/LANGUAGE_FEATURES.md, Operators / Comparison).
from tpy import ValueType


def is_none[T: ValueType](x: T) -> bool:
    if x is None:  # tpyc: error(/'x' is a 'T', which may be None at some instantiations/)
        return True
    return False


print(is_none(1))
