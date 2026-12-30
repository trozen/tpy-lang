# A user's `__setitem__` that borrows its value may write to it: no copy is made,
# so a readonly object is refused, as at any mutable parameter.
# Rule: docs/LANGUAGE_FEATURES.md "Storing a readonly object into a field".
from tpy import int32, readonly


class Box:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


class Bumper:
    def __setitem__(self, i: int32, v: Box) -> None:
        v.n = 9


def store(b: Bumper, x: readonly[Box]) -> None:
    b[0] = x  # tpyc: error(/Cannot pass readonly\[Box\] as mutable Box in assignment/)


def main() -> None:
    store(Bumper(), Box(1))


main()
