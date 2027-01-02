# A property store ends a None test on a sibling field. CPython prints 5; the
# refusal is BUGS.md#aug-assign-killed-optional-refused.
from tpy import int32


class H:
    o: int32 | None
    _i: int32

    def __init__(self) -> None:
        self.o = 5
        self._i = 0

    @property
    def i(self) -> int32:
        return self._i

    @i.setter
    def i(self, v: int32) -> None:
        self._i = v

    def add(self) -> int32:
        s = 0
        if self.o is not None:
            self.i = 1
            s += self.o  # tpyc: error(/Augmented assignment value must be a numeric type, got int32 \| None/)
        return s


def main() -> None:
    print(H().add())


main()
