# A mixed tuple returned or forwarded whole converts element by element:
# its readonly element is copied (warned), its mutable one moves; the copy
# shows where the caller's object stays as it was.
from tpy import Own, int32, readonly, nocopy


@nocopy
class N:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


class B:
    v: int32

    def __init__(self, v: int32) -> None:
        self.v = v


def mixed_return(t: tuple[Own[readonly[B]], Own[N]]) -> tuple[Own[B], Own[N]]:
    return t  # tpyc: warning(/copies B into owned storage \(tuple element 0\)/)


def tk(x: tuple[Own[B], Own[N]]) -> int32:  # tpyc: warning(/never consumed/)
    b, n = x
    b.v += 10
    return b.v + n.n


def mixed_forward(t: tuple[Own[readonly[B]], Own[N]]) -> int32:
    return tk(t)  # tpyc: warning(/copies B into owned storage \(tuple element 0\)/)


def main() -> None:
    a = B(1)
    # The caller's object is copied into the tuple argument.
    r = mixed_return((a, N(2)))  # tpyc: warning(/argument 't' tuple element 0/)
    r[0].v += 1
    a.v += 50
    print("tuple mixed return", r[0].v, r[1].n, a.v)
    b = B(3)
    # The caller's object is copied into the tuple argument.
    print("tuple mixed forward", mixed_forward((b, N(4))), b.v)  # tpyc: warning(/argument 't' tuple element 0/)
