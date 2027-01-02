# A setter that keeps an object that cannot be copied takes it as `Own[N]`: a
# bare `N` is lent.
# (A documented restriction: docs/LANGUAGE_FEATURES.md, Classes, property stores.)
from tpy import int32, nocopy


@nocopy
class N:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


class H:
    _b: N

    def __init__(self) -> None:
        self._b = N(0)

    @property
    def b(self) -> N:
        return self._b

    @b.setter
    def b(self, v: N) -> None:
        self._b = v  # tpyc: error(/cannot copy non-copyable type 'N' into field \(use Own/)


def main() -> None:
    h = H()
    h.b = N(1)
    print(h.b.n)


main()
