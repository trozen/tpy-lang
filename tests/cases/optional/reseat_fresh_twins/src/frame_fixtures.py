# What the generator and async twins share beyond fixtures.py: a varargs
# call whose argument tuple is a statement temporary, a call counter, a
# subclass result and a fresh holder.
from tpy import int32, Own
from fixtures import A, Holder


def total(*xs: int32) -> int32:
    n = 0
    for x in xs:
        n += x
    return n


class Calls:
    n: int32

    def __init__(self) -> None:
        self.n = 0

    def tick(self) -> int32:
        self.n += 1
        return 1


class S(A):
    pass


def mk_sub(n: int32) -> Own[S]:
    return S(n)


def make_holder(n: int32) -> Own[Holder]:
    return Holder(n)
