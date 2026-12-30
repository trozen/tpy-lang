# The pointer element would point at the readonly object, so the tuple is refused.
# Rule: docs/LANGUAGE_FEATURES.md "Storing a readonly object into a field".
from tpy import Ptr, int32, readonly


class Box:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


def store(xs: list[tuple[Box, Ptr[Box]]], x: readonly[Box]) -> None:
    xs.append((Box(0), x))  # tpyc: error(/Cannot take mutable pointer to read-only or temporary value in argument 'object' \(tuple element 1\)/)


def main() -> None:
    store([], Box(1))


main()
