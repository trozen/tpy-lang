# Containers of fresh readonly results hold them readonly, built in place; a
# conditional expression of named holders copies the one it selects (warned).
from tpy import Own, int32, readonly

from fixtures import A, mk, show, take


class K:
    k: int32

    def __init__(self, k: int32) -> None:
        self.k = k

    def __eq__(self, other: "K") -> bool:
        return self.k == other.k

    def __hash__(self) -> int:
        return hash(self.k)


def mkk(k: int32) -> Own[readonly[K]]:
    return K(k)


def literals() -> None:
    xs = [mk(1)]  # tpyc: ok
    show("literal list", xs[0])
    d = {1: mk(2)}  # tpyc: ok
    show("literal dict", d[1])
    s = {mkk(3)}  # tpyc: ok
    print("literal set", len(s))
    r = [mk(4)] * 2  # tpyc: warning(/each place gets its own copy of A; create a separate value for each/)
    show("literal repeat", r[1])


def comprehensions() -> None:
    ys = [mk(i) for i in range(2)]  # tpyc: ok
    show("comp inferred", ys[1])
    zs: list[readonly[A]] = [mk(i) for i in range(2)]  # tpyc: ok
    show("comp annotated", zs[1])
    dd = {i: mk(i) for i in range(2)}  # tpyc: ok
    show("comp dict", dd[1])


# a conditional expression of named holders copies the one it selects.
def select(c: bool) -> int32:
    p = mk(6)
    q = mk(7)
    return take(p if c else q)  # tpyc: warning(/copies A into owned storage/)


def main() -> None:
    literals()
    comprehensions()
    print("select", select(True), select(False))
