# `x is None` on a type parameter bounded `Default` is refused, though the
# NoneType fails the bound: an Optional such as `int32 | None` satisfies it
# (stricter by design: docs/LANGUAGE_FEATURES.md, Operators / Comparison).
from tpy import Default, int32


def missing[T: Default](x: T) -> bool:
    if x is None:  # tpyc: error(/'x' is a 'T', which may be None at some instantiations/)
        return True
    return False


v: int32 | None = None
print(missing(v))
