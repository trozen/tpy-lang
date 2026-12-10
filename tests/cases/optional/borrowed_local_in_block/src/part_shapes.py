# The init shapes of a block-first borrowed Optional local: free-function
# call, ternary with None, annotated declaration, user `__getitem__`,
# `dict.get`, a container Optional, a readonly receiver (`const Rec*`); and
# the inverse, a call through a `Callable` value, which hands back an
# Optional of its own rather than a borrow.
from typing import Callable
from tpy import Own, readonly
from fixtures import Bag, M, Rec, get, head


class Lists:
    d: dict[str, list[int]]

    def __init__(self) -> None:
        self.d = {"a": [1, 2, 3]}

    def get_xs(self, k: str) -> list[int] | None:
        if k in self.d:
            return self.d[k]
        return None


def free_call(m: M, k: int) -> None:
    if k > 0:
        hi = get(m)  # tpyc: ok
        if hi is not None:
            hi.n = 11
    print("free_call", head(m))


def ternary(m: M, k: int) -> None:
    if k > 0:
        hi = m.first() if k > 1 else None  # tpyc: ok
        if hi is not None:
            hi.n = 12
    print("ternary", head(m))


def annotated(m: M, k: int) -> None:
    if k > 0:
        hi: Rec | None = m.first()  # tpyc: ok
        if hi is not None:
            hi.n = 13
    print("annotated", head(m))


def subscript(b: Bag, k: int) -> None:
    if k > 0:
        hi = b[1]  # tpyc: ok
        if hi is not None:
            hi.n = 14
    print("subscript", b.recs[0].n, b.recs[1].n)


def dict_get(k: int) -> None:
    d = {1: Rec(5)}
    if k > 0:
        hi = d.get(1)  # tpyc: ok
        if hi is not None:
            hi.n = 15
    print("dict_get", d[1].n)


def container(ls: Lists, k: int) -> None:
    if k > 0:
        xs = ls.get_xs("a")  # tpyc: ok
        if xs is not None:
            xs.append(4)
    print("container", len(ls.d["a"]))


def readonly_receiver(ms: readonly[list[M]]) -> None:
    for m in ms:
        if len(m.items) > 0:
            # the @auto_readonly method lends a read-only pointer here
            hi = m.first()  # tpyc: ok
            if hi is not None:
                print("readonly_receiver", hi.n)


class Holder:
    r: Rec | None

    def __init__(self) -> None:
        self.r = Rec(18)

    @readonly
    def get(self) -> readonly[Rec | None]:
        return self.r


def readonly_method_loop(h: Holder) -> None:
    for i in range(2):
        t = h.get()  # tpyc: ok
        if t is not None:
            print("readonly_method_loop", i, t.n)


def make_rec() -> Own[Rec | None]:
    return Rec(18)


def callable_value(fn: Callable[[], Own[Rec | None]]) -> None:
    # an owning callable's result is held in a slot of its own at function
    # top level; first bound in a block it is refused like `make()`
    hi = fn()  # tpyc: ok
    if hi is not None:
        hi.n += 1
        print("callable_value", hi.n)
    cb: Callable[[], Own[Rec | None]] = fn
    lo = cb()  # tpyc: ok

    def inner() -> bool:
        u = cb()  # tpyc: ok
        return u is None
    print("callable_value local", lo is None, inner())


def main() -> None:
    free_call(M(), 1)
    ternary(M(), 2)
    annotated(M(), 1)
    subscript(Bag(), 1)
    dict_get(1)
    container(Lists(), 1)
    readonly_receiver([M(16), M(17)])
    readonly_method_loop(Holder())
    callable_value(make_rec)
