# `is` between two separately bounded type parameters is refused: neither
# is bounded by the other (`U: T` relates them; stricter by design:
# docs/LANGUAGE_FEATURES.md, Operators / Comparison).
from tpy import ReferenceType


def same[T: ReferenceType, U: ReferenceType](a: T, b: U) -> bool:
    return a is b  # tpyc: error(/'T' and 'U' are separate type parameters/)


xs = [1]
print(same(xs, xs))
