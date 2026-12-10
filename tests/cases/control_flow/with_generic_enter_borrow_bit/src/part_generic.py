# A generic context manager whose `__enter__` lends a module global: its
# instantiations read the same self-borrow verdict as the non-generic twin.
from typing import Iterator
from tpy import int32


class Res:
    v: int32

    def __init__(self, v: int32) -> None:
        self.v = v


SHARED = Res(7)


class CM[T]:
    tag: T

    def __init__(self, tag: T) -> None:
        # Warned rightly: a reference-type T is copied where CPython aliases.
        self.tag = tag  # tpyc: warning(/may copy T into field/)

    def __enter__(self) -> Res:
        return SHARED

    def __exit__(self, et, ev, tb) -> None:
        pass


class Plain:
    n: int32

    def __init__(self) -> None:
        self.n = 0

    def __enter__(self) -> Res:
        return SHARED

    def __exit__(self, et, ev, tb) -> None:
        pass


def generic_frame() -> Iterator[int32]:
    # `r` lends SHARED, not the manager: the frame keeps no manager home,
    # as for the non-generic twin below.
    with CM(1) as r:
        r.v += 1
    yield r.v
    # Writes SHARED itself.
    r.v += 10
    yield r.v


def plain_frame() -> Iterator[int32]:
    with Plain() as r:
        r.v += 1
    yield r.v
    r.v += 10
    yield r.v


def generic_inside() -> Iterator[int32]:
    # Suspends inside the `with` body, as the twins below.
    with CM(1) as r:
        yield r.v  # tpyc: ok
    # Writes SHARED after the suspension: the twin below reads it.
        r.v += 100
        yield r.v  # tpyc: ok


def plain_inside() -> Iterator[int32]:
    with Plain() as r:
        yield r.v  # tpyc: ok
        r.v += 100
        yield r.v  # tpyc: ok


def main() -> None:
    for v in generic_frame():
        print("generic", v)
    for v in plain_frame():
        print("plain", v)
    print("shared", SHARED.v)
    for v in generic_inside():
        print("generic_inside", v)
    for v in plain_inside():
        print("plain_inside", v)
