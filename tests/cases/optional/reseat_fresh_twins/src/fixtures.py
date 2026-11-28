# The @nocopy payload and its holders the sections share: a copy at any
# boundary fails the C++ build.
from tpy import int32, Own, nocopy


@nocopy
class A:
    def __init__(self, n: int32) -> None:
        self.n = n


class Holder:
    o: A | None

    def __init__(self, n: int32) -> None:
        self.o = A(n)


def make_opt(n: int32) -> Own[A | None]:
    if n > 0:
        return A(n)
    return None


def pick(h: Holder) -> A | None:
    return h.o


def show(x: A | None) -> int32:
    return -1 if x is None else x.n
