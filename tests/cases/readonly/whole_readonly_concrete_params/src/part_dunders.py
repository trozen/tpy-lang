# Implicitly readonly dunders pass their parameter on to a @readonly callee,
# and receive a readonly operand as callees.
from tpy import readonly, int32


@readonly
def same_n(a: "V", b: "V") -> bool:
    return a.n == b.n


@readonly
def summed(a: "V", b: "V") -> int32:
    return a.n + b.n


class V:
    def __init__(self, n: int32) -> None:
        self.n = n

    # implicit dunder: __eq__ / __add__ pass their parameter on
    def __eq__(self, o: "V") -> bool:
        return same_n(self, o)  # tpyc: ok

    def __add__(self, o: "V") -> int32:
        return summed(self, o)  # tpyc: ok


class W:
    def __init__(self, n: int32) -> None:
        self.n = n

    def __lt__(self, o: "W") -> bool:
        return self.n < o.n

    def __eq__(self, o: "W") -> bool:
        return self.n == o.n

    def __contains__(self, o: "W") -> bool:
        return self.n >= o.n


# implicit dunders as callees: the right operand is the readonly parameter
@readonly
def compare(a: W, b: W) -> int32:
    r = 0
    if a < b:  # tpyc: ok
        r += 1
    if a == b:  # tpyc: ok
        r += 10
    if b in a:  # tpyc: ok
        r += 100
    return r


def main() -> None:
    a = V(3)
    b = V(3)
    print("dunder:", a == b, a + b)
    b.n = 4
    print("dunder:", a == b, a + b)
    x = W(3)
    y = W(3)
    print("dunder callee:", compare(x, y))
    y.n = 4
    print("dunder callee:", compare(x, y))
