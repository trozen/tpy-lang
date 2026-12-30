# A readonly object of a `@nocopy` subclass is not stored into a field of its
# copyable base: the copy would take the base part only.
# Rule: docs/LANGUAGE_FEATURES.md "Storing a readonly object into a field".
from tpy import int32, nocopy, readonly


class Box:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


@nocopy
class Token(Box):
    k: int32

    def __init__(self, n: int32) -> None:
        super().__init__(n)
        self.k = 0


class Holder:
    b: Box

    def __init__(self) -> None:
        self.b = Box(0)


def store(h: Holder, x: readonly[Token]) -> None:
    h.b = x  # tpyc: error(/Cannot pass readonly\[Token\] as mutable Box in assignment/)


def main() -> None:
    store(Holder(), Token(1))


main()
