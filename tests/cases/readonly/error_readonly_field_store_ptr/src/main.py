# A mutable pointer field shares what it points at, so no copy protects the
# readonly source: the store is refused.
# Rule: docs/LANGUAGE_FEATURES.md "Storing a readonly object into a field".
from typing import Optional
from tpy import Ptr, int32, readonly


class Box:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


class Holder:
    p: Ptr[Box]

    def __init__(self, p: Ptr[Box]) -> None:
        self.p = p


def store(h: Holder, x: Optional[readonly[Box]]) -> None:
    h.p = x  # tpyc: error(/expected Ptr\[Box\], got readonly\[Box\] \| None/)


def main() -> None:
    b = Box(1)
    store(Holder(b), b)


main()
