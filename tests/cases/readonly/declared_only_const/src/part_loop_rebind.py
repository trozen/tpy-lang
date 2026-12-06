# A loop variable of a tuple or value union that the body rebinds takes the
# element by value, as a scalar one does: the rebind never writes the source.


class P:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    def __repr__(self) -> str:
        return f"P({self.n})"


class Q:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    def __repr__(self) -> str:
        return f"Q({self.n})"


def lists() -> None:
    ts = [(1, 2), (3, 4)]
    for t in ts:
        t = (9, 9)  # tpyc: ok
    us: list[int | str] = [1, "x"]
    for u in us:
        u = 7  # tpyc: ok
    print("rebind list", ts, us)


def keys() -> None:
    s = {(1, 2)}
    for e in s:
        e = (5, 5)  # tpyc: ok
    d = {(1, 2): 0}
    for k in d:
        k = (7, 7)  # tpyc: ok
    print("rebind keys", s, (1, 2) in s, d)


class Walker:
    def method(self, ts: list[tuple[int, int]]) -> None:
        for t in ts:
            # A rebind on one path only.
            if t[0] == 1:
                t = (5, 5)  # tpyc: ok
            print("rebind method", t[0])


def head_and_closure(xs: list[tuple[tuple[int, int], int]]) -> None:
    for a, c in xs:
        a = (7, 7)  # tpyc: ok
        c = 8

    def inner() -> None:
        for h in xs:
            h = ((0, 0), 0)  # tpyc: ok
    inner()
    print("rebind head closure", xs)


def unbound_refers() -> None:
    # Not rebound: a union of records still refers to the element.
    rs: list[P | Q] = [P(1), Q(2)]
    for r in rs:
        if isinstance(r, P):
            r.n += 10  # tpyc: ok
    print("refers", rs)


def main() -> None:
    lists()
    keys()
    ts = [(1, 2), (3, 4)]
    Walker().method(ts)
    print("rebind method after", ts)
    head_and_closure([((1, 2), 3)])
    unbound_refers()
