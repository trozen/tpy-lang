# An Optional pointer element would point at the readonly tuple's object.
# Rule: docs/LANGUAGE_FEATURES.md "Storing a readonly object into a field".
from tpy import Ptr, int32, readonly


class Box:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


class Holder:
    f: tuple[Box, Ptr[Box] | None]

    def __init__(self) -> None:
        self.f = (Box(0), None)


def store(h: Holder, t: readonly[tuple[Box, Box | None]]) -> None:
    h.f = t  # tpyc: error(/Cannot pass readonly\[Box\] as mutable Box in assignment/)


def main() -> None:
    b = Box(1)
    store(Holder(), (b, b))


main()
