# A property store ends the None tests and bounds a call of the setter ends: on
# the value, a sibling field of the receiver, a global. A local keeps its own.
from typing import Iterator
from tpy import int32
from fixtures import B, C

limit: int32 | None = 5


class Wipe:
    c: C | None
    k: int32
    _b: B
    _l: list[int32]

    def __init__(self) -> None:
        self.c = C(4)
        self.k = 0
        self._b = B(0)
        self._l = []

    @property
    def b(self) -> B:
        return self._b

    @b.setter
    def b(self, v: B) -> None:
        v.c = None
        v.n = 0

    @property
    def xs(self) -> list[int32]:
        return self._l

    @xs.setter
    def xs(self, v: list[int32]) -> None:
        v.clear()

    @property
    def own(self) -> int32:
        return self.k

    @own.setter
    def own(self, v: int32) -> None:
        self.c = None

    @property
    def glob(self) -> int32:
        return self.k

    @glob.setter
    def glob(self, v: int32) -> None:
        global limit
        limit = None

    @property
    def keyed(self) -> B:
        return self._b

    @keyed.setter
    def keyed(self, v: B) -> None:
        v.n += 1
        self.k = v.n


def value_test(h: Wipe, x: B) -> None:
    if x.c is not None:
        h.b = x
        try:
            v = x.c.n  # tpyc: warning(/None/)
            print("value test", v)
        except AttributeError:
            print("value: None")


def value_divisor(h: Wipe, x: B) -> None:
    if x.n != 0:
        h.b = x
        try:
            v = 10 // x.n
            print("value divisor", v)
        except ZeroDivisionError:
            print("value: zero")


def value_bound(h: Wipe, xs: list[int32]) -> None:
    for i in range(len(xs)):
        h.xs = xs
        try:
            v = xs[i]  # tpyc: bounds_checked(xs)
            print("value bound", v)
        except IndexError:
            print("value: out of range")


def sibling(h: Wipe) -> None:
    if h.c is not None:
        h.own = 1
        try:
            v = h.c.n  # tpyc: warning(/None/)
            print("sibling", v)
        except AttributeError:
            print("sibling: None")


def glob(h: Wipe) -> None:
    if limit is not None:
        h.glob = 1
        try:
            v = limit + 1  # tpyc: warning(/None/)
            print("global", v)
        except TypeError:
            print("global: None")


def local(h: Wipe, n: int32 | None) -> None:
    if n is not None:
        h.own = 1
        print("local", n + 1)  # tpyc: ok


def walk(ps: list[B]) -> Iterator[B]:
    for p in ps:
        yield p


def key(b: B) -> int32:
    return b.n


def hoisted(h: Wipe) -> None:
    ps = [B(1), B(5)]
    # The key's hoisted result is a copy, reported as a method call's is.
    h.keyed = max(walk(ps), key=key)  # tpyc: warning(/copies B into argument 'v'/)
    print("hoisted", h.k)


def main() -> None:
    value_test(Wipe(), B(1))
    value_divisor(Wipe(), B(1))
    value_bound(Wipe(), [1])
    sibling(Wipe())
    glob(Wipe())
    local(Wipe(), 1)
    hoisted(Wipe())
