# A method and a function of one name, and names of the program that make names of the output alike.
from tpy import *


class Q:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n

    def bump(self) -> None:
        self.n += 1

    def both(self) -> None:
        # The method, and then the function of the module.
        self.bump()
        bump(self)


def bump(q: Q) -> None:
    q.n += 10


def numbered() -> None:
    # Each object needs a name of its own in the output. The first one of `x1` and the eleventh of
    # `x` may not get the same.
    x1 = Q(100)
    r = x1
    x1 = Q(200)
    x = Q(0)
    x = Q(1)
    x = Q(2)
    x = Q(3)
    x = Q(4)
    x = Q(5)
    x = Q(6)
    x = Q(7)
    x = Q(8)
    x = Q(9)
    x = Q(10)
    x.bump()
    r.bump()
    print("numbered", x.n)
    print("numbered", r.n)
    print("numbered", x1.n)


def parameter(x0: str, c: bool) -> None:
    # The parameter has another name until it is copied, which `param_x` and a number make, too.
    x0 += "?"
    param_x = Q(1)
    if c:
        param_x = Q(2)
    param_x.bump()
    print("parameter", x0)
    print("parameter", param_x.n)


def same_names() -> None:
    q = Q(1)
    q.bump()
    bump(q)
    print("bump", q.n)
    q.both()
    print("both", q.n)
    numbered()
    parameter("x0", True)
