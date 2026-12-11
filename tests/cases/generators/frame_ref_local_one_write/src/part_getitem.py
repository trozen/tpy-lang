# A frame local bound off a holder's class `__getitem__` (subscript and its
# explicit call): an @auto_readonly one is a mutable alias on a mutable holder
# and a const one on a readonly holder; and the local's field is destroyed
# before the holder's storage it borrows when the generator is abandoned.
from typing import Iterator

from tpy import auto_readonly, int32, readonly


class DP:
    n: int32
    tag: str

    def __init__(self, n: int32, tag: str) -> None:
        self.n = n
        self.tag = tag

    def __del__(self) -> None:
        print(self.tag, "drop P")


class In:
    p: DP

    def __init__(self, n: int32, tag: str) -> None:
        self.p = DP(n, tag)


class AutoH:
    inner: In

    def __init__(self, n: int32, tag: str) -> None:
        self.inner = In(n, tag)

    @auto_readonly
    def __getitem__(self, i: int32) -> auto_readonly[In]:
        return self.inner


class RoH:
    inner: In

    def __init__(self, n: int32, tag: str) -> None:
        self.inner = In(n, tag)

    @readonly
    def __getitem__(self, i: int32) -> readonly[In]:
        return self.inner


# @auto_readonly __getitem__ on a mutable holder: both spellings alias `P*`
def auto_mut_gen(h: AutoH) -> Iterator[int32]:
    x = h[0].p  # tpyc: ok
    y = h.__getitem__(0).p  # tpyc: ok
    yield 0
    x.n += 1  # written through the alias, seen through the holder
    y.n += 10
    yield h[0].p.n


# @auto_readonly __getitem__ on a readonly holder: both spellings are `const P*`
def auto_ro_gen(h: readonly[AutoH]) -> Iterator[int32]:
    x = h[0].p  # tpyc: ok
    y = h.__getitem__(0).p  # tpyc: ok
    yield 0
    yield x.n + y.n


def inner(p: DP) -> Iterator[DP]:
    try:
        yield p
        yield p
    finally:
        print(p.tag, "inner finally")


def inner_ro(p: readonly[DP]) -> Iterator[readonly[DP]]:
    try:
        yield p
        yield p
    finally:
        print(p.tag, "inner finally")


# abandoned: the frame local `g` borrowing the holder's P closes before P drops
def order_explicit() -> Iterator[int32]:
    for h in [AutoH(7, "order explicit:")]:
        x = h.__getitem__(0).p  # the storage root is `h`, past the call
        g = inner(x)
        for y in g:
            yield y.n
        del g


# the same through a readonly-declared class subscript
def order_const_sub() -> Iterator[int32]:
    for h in [RoH(8, "order const sub:")]:
        x = h[0].p  # the storage root is `h`, past the const subscript
        g = inner_ro(x)
        for y in g:
            yield y.n
        del g


def abandon_explicit() -> None:
    it = order_explicit()
    for v in it:
        print("order explicit:", v)
        break


def abandon_const_sub() -> None:
    it = order_const_sub()
    for v in it:
        print("order const sub:", v)
        break


def run_auto_mut() -> None:
    h = AutoH(1, "auto mut:")
    for n in auto_mut_gen(h):
        print("auto mut:", n)
    print("auto mut after:", h.inner.p.n)


def run_auto_ro() -> None:
    r = AutoH(2, "auto ro:")
    for n in auto_ro_gen(r):
        print("auto ro:", n)


def main() -> None:
    run_auto_mut()
    run_auto_ro()
    abandon_explicit()
    abandon_const_sub()
