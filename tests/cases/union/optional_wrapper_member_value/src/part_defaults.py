# A member-value default of `Expr | None` (and of `Expr`) is the same
# temporary the explicit argument is: `dflt()` and `dflt(0)` agree.
from tpy import Array, Own, int32, readonly
from typing import Iterator, Protocol
from fixtures import Expr

type Local = int32 | list[Local]


def dflt(x: Expr | None = 0, y: int32 = 1) -> int32:
    if x is None:
        return 8 + y
    return 11 + y


def ro_dflt(x: readonly[Expr] = 3) -> int32:
    if isinstance(x, list):
        return len(x)
    return 11


def own_dflt(x: Own[Expr] = 4) -> Own[Expr]:
    return x


def plain(x: Expr = 5) -> int32:
    if isinstance(x, list):
        return len(x)
    return 11


def local_dflt(x: Local | None = 0) -> int32:
    # A wrapper this module declares follows its free-function prototypes:
    # the omitted default is filled at the call instead.
    return 8 if x is None else 11


def ident(x: Expr | None = 0) -> Expr | None:
    return x


def gen(x: readonly[Expr] = 5) -> Iterator[int32]:
    yield ro_dflt(x)


class E:
    got: int32

    # The constructor's default keeps the class default-constructible.
    def __init__(self, x: Expr | None = 0) -> None:
        self.got = 8 if x is None else 11

    def m(self, x: Expr | None = 0) -> int32:
        return 8 if x is None else 11

    @staticmethod
    def s(x: Expr | None = 0) -> int32:
        return 8 if x is None else 11


class HasM(Protocol):
    def m(self) -> int32: ...


def via_protocol(h: HasM) -> int32:
    return h.m()


def main() -> None:
    # The omitted default, a skipped keyword and the explicit argument agree.
    print("default free", dflt(), dflt(y=2), dflt(0), dflt(None))  # tpyc: ok
    print("default plain", plain(), plain(6))  # tpyc: ok
    # A readonly parameter binds the temporary, an owned one takes it.
    print("default readonly own", ro_dflt(), plain(own_dflt()))  # tpyc: ok
    print("default local", local_dflt(), local_dflt(None))  # tpyc: ok
    # The omitted default is a temporary of the statement, as the explicit
    # argument of `ident(0)` is: the result may not outlive it.
    r = ident()  # tpyc: warning(/the default argument is a temporary/)
    v = 3
    # The explicit member values are the call's temporaries alike.
    r0 = ident(0)  # tpyc: warning(/borrows from temporary argument/)
    rv = ident(v)  # tpyc: warning(/borrows from temporary argument/)
    rk = ident(x=0)  # tpyc: warning(/borrows from temporary argument/)
    # A generator's omitted default is a temporary of the statement too;
    # the frame bound here would outlive it (not iterated).
    it = gen()  # tpyc: warning(/the default argument is a temporary/)
    print("default gen", list(gen()))
    print("default ctor", E().got, E(None).got)  # tpyc: ok
    print("default method", E().m(), E.s())  # tpyc: ok
    # An all-default constructor builds each element.
    arr = Array[E, 2]()  # tpyc: ok
    print("default array", arr[0].got, arr[1].got)
    print("default protocol", via_protocol(E()))  # tpyc: ok
