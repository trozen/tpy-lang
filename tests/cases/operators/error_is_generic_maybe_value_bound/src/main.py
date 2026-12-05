# `is` on a `T` whose bound admits value types and objects alike (`Hashable`)
# is refused, and the hint asks for a reference bound in its place (stricter
# by design: docs/LANGUAGE_FEATURES.md, Operators / Comparison).
from tpy import Hashable


def same[T: Hashable](a: T, b: T) -> bool:
    return a is b  # tpyc: error(/'T' may be a value type, which has no identity: its bound 'Hashable' admits value types; use a reference bound instead \('T: ReferenceType'\)/)


print(same(1, 2))
