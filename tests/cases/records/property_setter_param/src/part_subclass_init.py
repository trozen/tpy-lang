# `self.p = v` in a subclass constructor, `p` a property of a base: the setter
# runs, no field `p` is declared. A field the constructor introduces still is.
from tpy import int32
from fixtures import B


class A:
    _n: int32
    _b: B

    def __init__(self) -> None:
        self._n = 0
        self._b = B(0)

    @property
    def n(self) -> int32:
        return self._n

    @n.setter
    def n(self, v: int32) -> None:
        self._n = v * 2

    @property
    def b(self) -> B:
        return self._b

    @b.setter
    def b(self, v: B) -> None:
        v.n += 10


class M(A):
    def __init__(self, k: int32, x: B) -> None:
        super().__init__()
        self.n = k
        self.b = x
        self.extra = k


class S(M):
    def __init__(self, k: int32, x: B) -> None:
        super().__init__(k, x)
        self.n = k + 1
        self.b = x


class G[T]:
    k: int32

    def __init__(self) -> None:
        self.k = 0

    @property
    def t(self) -> int32:
        return self.k

    @t.setter
    def t(self, v: int32) -> None:
        self.k = v + 1


class GS(G[int32]):
    def __init__(self, v: int32) -> None:
        super().__init__()
        self.t = v


def main() -> None:
    x = B(1)
    m = M(5, x)
    print("base property", m.n, m.extra, x.n)
    s = S(5, x)
    print("two levels", s.n, s.extra, x.n)
    print("generic base", GS(3).t)
