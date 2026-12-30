# A tuple with a readonly part and the wrong length is a mismatch, not a copy.
from tpy import int32, readonly


class Box:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


class Holder:
    f: tuple[Box, int32]

    def __init__(self) -> None:
        self.f = (Box(0), 0)


def store(h: Holder, x: readonly[Box]) -> None:
    h.f = (x, 1, 2)  # tpyc: error(/tuple/)


def main() -> None:
    store(Holder(), Box(1))


main()
