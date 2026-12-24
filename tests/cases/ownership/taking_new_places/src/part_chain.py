# A chained store of which at most one target keeps an object of its own.
from tpy import Ptr, copy, int32

from fixtures import P, W


class Node:
    ptr: Ptr[P]
    n: int32
    m: int32

    def __init__(self, ptr: Ptr[P]) -> None:
        self.ptr = ptr
        self.n = 0
        self.m = 0


def names() -> None:
    a = b = P(1)  # tpyc: ok
    a.v = 9
    print("names", b.v)


def pointers(p: P, q: P) -> None:
    n = Node(q)
    m = Node(q)
    n.ptr = m.ptr = p  # tpyc: ok
    n.ptr.v = 9
    print("pointers", p.v, m.ptr.v)


def numbers(p: P) -> None:
    n = Node(p)
    n.n = n.m = 4  # tpyc: ok
    print("numbers", n.n, n.m)


# The spelling the warning asks for: a value for each target.
def separate(w: W, x: W, p: P) -> None:
    w.a = copy(p)  # tpyc: ok
    x.a = copy(p)  # tpyc: ok
    w.a.v = 9
    print("separate", x.a.v, p.v)


def main() -> None:
    names()
    pointers(P(1), P(2))
    numbers(P(1))
    separate(W(1), W(2), P(3))
