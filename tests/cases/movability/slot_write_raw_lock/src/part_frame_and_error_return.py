# Raw-lock holders written into a slot by rebuilding it: a generator
# `with` target rebound after a yield, a try-hoisted `@error_return` bind.
from typing import Iterator
from tpy import int32, Own, error_return, ReturnException
from tpy.sync import _RawMutex


class E(Exception, ReturnException):
    pass


class Holder:
    m: _RawMutex
    n: int32

    def __init__(self, n: int32) -> None:
        self.m = _RawMutex()
        self.n = n


class Mgr:
    def __init__(self, n: int32) -> None:
        self.n = n

    def __enter__(self) -> Own[Holder]:
        return Holder(self.n)

    def __exit__(self, et, ev, tb) -> None:
        pass


def frame_with() -> Iterator[int32]:
    # The by-value `__enter__()` result lands in the frame, then a rebind
    # rebuilds the holder there.
    with Mgr(5) as h:
        yield h.n
        h = Holder(9)
        yield h.n


@error_return(E)
def make(n: int32) -> Own[Holder]:
    if n < 0:
        raise E
    return Holder(n)


def try_hoist(n: int32) -> None:
    # The checked result lands in the optional declared ahead of the try.
    try:
        h = make(n)
    except E:
        return
    print("try_hoist", h.n)


@error_return(E)
def first_bind(n: int32) -> int32:
    # The holder is built from the checked result, with no slot to assign.
    h = make(n)
    return h.n


def main() -> None:
    print("frame_with", list(frame_with()))
    try_hoist(4)
    try:
        r = first_bind(6)
        print("first_bind", r)
    except E:
        print("first_bind error")
