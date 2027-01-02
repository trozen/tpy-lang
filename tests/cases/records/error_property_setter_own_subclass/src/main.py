# A setter's `Own[A]` takes an `A` itself: a subclass object would lose its own
# fields.
# (A documented restriction: docs/LANGUAGE_FEATURES.md, Classes, property stores.)
from tpy import int32, Own


class A:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


class S(A):
    pass


class H:
    _p: A

    def __init__(self) -> None:
        self._p = A(0)

    @property
    def p(self) -> A:
        return self._p

    @p.setter
    def p(self, v: Own[A]) -> None:
        self._p = v


def main() -> None:
    h = H()
    h.p = S(4)  # tpyc: error(/argument 'v': expected A, got S/)
    print(h.p.n)


main()
