# The value is checked against the setter's parameter, whatever the getter
# returns: wider, narrower, another type.
from tpy import int32
from fixtures import B


class H:
    _b: B
    _o: B | None

    def __init__(self) -> None:
        self._b = B(7)
        self._o = None

    @property
    def wider(self) -> B:
        return self._b

    @wider.setter
    def wider(self, v: B | None) -> None:
        if v is not None:
            v.n += 10
        else:
            self._b.n = 0

    @property
    def narrower(self) -> B | None:
        return self._o

    @narrower.setter
    def narrower(self, v: B) -> None:
        v.n += 10

    @property
    def other(self) -> B:
        return self._b

    @other.setter
    def other(self, v: int32) -> None:
        self._b.n = v


def main() -> None:
    h = H()
    x = B(1)
    h.wider = x  # tpyc: ok
    h.wider = None  # tpyc: ok
    print("wider", x.n, h.wider.n)
    h.narrower = x  # tpyc: ok
    print("narrower", x.n)
    h.other = 5  # tpyc: ok
    print("other", h.other.n)
