# `x is None` on a type parameter bounded by another one, itself bounded by a
# protocol, is refused as at that parameter: a nullable `Ptr[Animal]`
# satisfies `Deref` (stricter by design: docs/LANGUAGE_FEATURES.md, Operators /
# Comparison).
from tpy import Deref, Ptr


class Animal:
    def __init__(self, name: str) -> None:
        self.name = name


def describe[T: Deref[Animal], U: T](x: U) -> str:
    if x is None:  # tpyc: error(/'x' is a 'U', which may be None at some instantiations/)
        return "none"
    return "obj"


def main() -> None:
    p: Ptr[Animal] = None
    print(describe(p))


main()
