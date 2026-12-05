# `x is None` on a type parameter bounded by a protocol is refused, even when
# the NoneType fails the bound: a nullable `Ptr[Animal]` satisfies `Deref`
# (stricter by design: docs/LANGUAGE_FEATURES.md, Operators / Comparison).
from tpy import Deref, Ptr


class Animal:
    def __init__(self, name: str) -> None:
        self.name = name


def describe[T: Deref[Animal]](x: T) -> str:
    if x is None:  # tpyc: error(/'x' is a 'T', which may be None at some instantiations/)
        return "none"
    return "obj"


p: Ptr[Animal] = None
print(describe(p))
