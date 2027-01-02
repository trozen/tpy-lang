# `self.p = v` in a subclass constructor stores to the inherited property,
# which has no setter here.
from tpy import int32


class A:
    _n: int32

    def __init__(self) -> None:
        self._n = 1

    @property
    def p(self) -> int32:
        return self._n


class S(A):
    def __init__(self, k: int32) -> None:
        super().__init__()
        self.p = k  # tpyc: error(/Property 'p' is read-only \(no setter defined\)/)


def main() -> None:
    print(S(2).p)


main()
