# At a loop or handler entry a property store in the body ends the facts its
# setter may write. A plain field store ends only its own.
from tpy import int32, Own
from fixtures import B, C

limit: int32 | None = 5


class Wipe:
    c: C | None
    _b: B
    _l: list[int32]

    def __init__(self) -> None:
        self.c = C(4)
        self._b = B(0)
        self._l = []

    @property
    def b(self) -> B:
        return self._b

    @b.setter
    def b(self, v: B) -> None:
        v.c = None

    @property
    def own(self) -> int32:
        return 0

    @own.setter
    def own(self, v: int32) -> None:
        self.c = None

    @property
    def glob(self) -> int32:
        return 0

    @glob.setter
    def glob(self, v: int32) -> None:
        global limit
        limit = None

    @property
    def fail(self) -> B:
        return self._b

    @fail.setter
    def fail(self, v: B) -> None:
        v.c = None
        raise ValueError("x")

    @property
    def xs(self) -> list[int32]:
        return self._l

    @xs.setter
    def xs(self, v: list[int32]) -> None:
        v.clear()


class Plain:
    """`b` and `own` are fields here."""
    b: int32
    own: int32
    c: C | None

    def __init__(self) -> None:
        self.b = 0
        self.own = 0
        self.c = C(4)


def mk() -> Own[Wipe]:
    return Wipe()


def name(h: Wipe, x: B) -> None:
    if x.c is not None:
        for _ in range(2):
            try:
                v = x.c.n  # tpyc: warning(/None/)
                print("name", v)
            except AttributeError:
                print("name None")
            h.b = x


def element(hs: list[Wipe], x: B) -> None:
    if x.c is not None:
        for _ in range(2):
            try:
                v = x.c.n  # tpyc: warning(/None/)
                print("element", v)
            except AttributeError:
                print("element None")
            hs[0].b = x


def fresh(x: B) -> None:
    if x.c is not None:
        for _ in range(2):
            try:
                v = x.c.n  # tpyc: warning(/None/)
                print("fresh", v)
            except AttributeError:
                print("fresh None")
            mk().b = x


def conditional(h: Wipe, g: Wipe, x: B) -> None:
    if x.c is not None:
        for i in range(2):
            try:
                v = x.c.n  # tpyc: warning(/None/)
                print("conditional", v)
            except AttributeError:
                print("conditional None")
            (h if i == 0 else g).b = x


def nested(h: Wipe, x: B) -> None:
    if x.c is not None:
        for _ in range(2):
            try:
                v = x.c.n  # tpyc: warning(/None/)
                print("nested", v)
            except AttributeError:
                print("nested None")

            def run() -> None:
                h.b = x

            run()


def sibling(h: Wipe) -> None:
    if h.c is not None:
        for i in range(2):
            try:
                v = h.c.n  # tpyc: warning(/None/)
                print("sibling", v)
            except AttributeError:
                print("sibling None")
            h.own = i


# No call but the store: any other would end the test on its own.
def glob(h: Wipe) -> int32:
    n = 0
    s = 0
    if limit is not None:
        while n < 2:
            try:
                s += limit + 1  # tpyc: warning(/None/)
            except TypeError:
                s += 100
            h.glob = n
            n += 1
    return s


def bound(h: Wipe, xs: list[int32]) -> None:
    for i in range(len(xs)):
        for _ in range(2):
            try:
                v = xs[i]  # tpyc: bounds_checked(xs)
                print("bound", v)
            except IndexError:
                print("bound: out of range")
            h.xs = xs


def handler(h: Wipe, x: B) -> None:
    if x.c is not None:
        try:
            h.fail = x
        except ValueError:
            try:
                v = x.c.n  # tpyc: warning(/None/)
                print("handler", v)
            except AttributeError:
                print("handler None")


def plain(p: Plain, xs: list[int32]) -> None:
    if p.c is not None:
        for i in range(len(xs)):
            print("plain", p.c.n, xs[i])  # tpyc: ok # tpyc: bounds_safe(xs)
            p.b = i
            p.own = i


def main() -> None:
    name(Wipe(), B(1))
    element([Wipe()], B(1))
    fresh(B(1))
    conditional(Wipe(), Wipe(), B(1))
    nested(Wipe(), B(1))
    sibling(Wipe())
    print("glob", glob(Wipe()))
    bound(Wipe(), [1])
    handler(Wipe(), B(1))
    plain(Plain(), [1, 2, 3])
