# A `__setitem__` that borrows a tuple refuses a readonly one at its reference
# element and names copy(t); storage that keeps its own object copies it
# (readonly_field_store_copies).
# Rule: docs/LANGUAGE_FEATURES.md "Storing a readonly object into a field".
from tpy import int32, readonly


class Box:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


class Bumper:
    def __setitem__(self, i: int32, v: tuple[Box, int32]) -> None:
        v[0].n = 9


def store(b: Bumper, t: readonly[tuple[Box, int32]]) -> None:
    b[0] = t  # tpyc: error(/Cannot pass readonly\[Box\] as mutable Box in assignment \(tuple element 0\) -- use copy\(t\) to store a mutable copy/)


def main() -> None:
    store(Bumper(), (Box(1), 2))


main()
