# A pointer inside a union member would share the readonly source, so the store is
# refused. Rule: docs/LANGUAGE_FEATURES.md "Storing a readonly object into a field".
from tpy import Ptr, int32, readonly


class Box:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


class Holder:
    f: tuple[Box, Ptr[Box]] | int32

    def __init__(self) -> None:
        self.f = 0


def store(h: Holder, t: readonly[tuple[Box, Box | None]]) -> None:
    h.f = t  # tpyc: error(/Type mismatch in assignment: expected int32 \| tuple\[Box, Ptr\[Box\]\]/)


def main() -> None:
    b = Box(1)
    store(Holder(), (b, b))


main()
