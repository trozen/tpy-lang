# One element of the field is a mutable pointer that would share the readonly
# source, so the whole tuple is refused although element 0 alone could be copied.
# The named copy(t) does not build yet: BUGS.md#copy-tuple-optional-into-ptr-element-gpp.
# Rule: docs/LANGUAGE_FEATURES.md "Storing a readonly object into a field".
from tpy import Ptr, int32, readonly


class Box:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


class Holder:
    f: tuple[Box, Ptr[Box]]

    def __init__(self, p: Ptr[Box]) -> None:
        self.f = (Box(0), p)


def store(h: Holder, t: readonly[tuple[Box, Box | None]]) -> None:
    h.f = t  # tpyc: error(/Cannot pass readonly\[Box\] as mutable Box in assignment/)


def main() -> None:
    b = Box(1)
    store(Holder(b), (b, b))


main()
