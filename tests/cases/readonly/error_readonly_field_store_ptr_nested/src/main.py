# A pointer below an Optional and a nested tuple shares the readonly source too.
# Rule: docs/LANGUAGE_FEATURES.md "Storing a readonly object into a field".
from tpy import Ptr, int32, readonly


class Box:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


class Holder:
    f: tuple[Box, tuple[int32, Ptr[Box]]] | None

    def __init__(self) -> None:
        self.f = None


def store(h: Holder, t: readonly[tuple[Box, tuple[int32, Box | None]]]) -> None:
    h.f = t  # tpyc: error(/Cannot pass readonly\[Box\] as mutable Box in assignment/)


def main() -> None:
    b = Box(1)
    store(Holder(), (b, (1, b)))


main()
