# A property setter is a call: a readonly object is refused at its mutable
# parameter, not copied as a plain field store copies it.
# Rule: docs/LANGUAGE_FEATURES.md "Storing a readonly object into a field".
from tpy import int32, readonly


class Box:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


class Holder:
    _b: Box

    def __init__(self) -> None:
        self._b = Box(0)

    @property
    def b(self) -> Box:
        return self._b

    @b.setter
    def b(self, v: Box) -> None:
        v.n = 5
        self._b = v  # tpyc: warning(/copies Box into field/)


def store(h: Holder, x: readonly[Box]) -> None:
    h.b = x  # tpyc: error(/Cannot pass readonly\[Box\] as mutable Box in argument 'v'/)


def main() -> None:
    store(Holder(), Box(1))


main()
