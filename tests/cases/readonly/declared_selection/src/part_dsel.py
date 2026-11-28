# Overload selection reads the declaration at a callback slot and inside a
# candidate's trial, alike for a local and an imported provider.
from typing import Protocol
from tpy import Fn, dispatch, int32, readonly
from provider import Dial


class Reader(Protocol):
    @readonly
    def read(self) -> int32: ...


class Tagged(Protocol):
    def tag(self) -> int32: ...


class Gauge:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n

    def read(self) -> int32:
        return self.n


class Meter:
    @readonly
    def read(self) -> int32:
        return 2


# A function reference at an Fn[[Gauge], int32] slot: the generic variant's
# bound is unmet by declaration, so only the concrete one fits.
@dispatch
def score[T: Reader](x: T) -> int32:
    return x.read()


@dispatch
def score(x: Gauge) -> int32:
    return 10


@dispatch
def score(x: int32) -> int32:
    return 20


@dispatch
def select(f: Fn[[Gauge], int32], v: int32) -> int32:
    return 10


@dispatch
def select(f: Fn[[int32], int32], v: float) -> int32:
    return 20


# The same with the provider imported.
@dispatch
def score_dial[T: Reader](x: T) -> int32:
    return x.read()


@dispatch
def score_dial(x: Dial) -> int32:
    return 10


@dispatch
def score_dial(x: int32) -> int32:
    return 20


@dispatch
def select_dial(f: Fn[[Dial], int32], v: int32) -> int32:
    return 10


@dispatch
def select_dial(f: Fn[[int32], int32], v: float) -> int32:
    return 20


def read[T: Reader](x: T) -> int32:
    return x.read()


# A generic callback fits only the slot its bound meets by declaration
# (Meter).
@dispatch
def pick(f: Fn[[Meter], int32], v: int32) -> int32:
    return 2


@dispatch
def pick(f: Fn[[Gauge], int32], v: int32) -> int32:
    return 1


@dispatch
def choose(x: Tagged, n: float) -> int32:
    return 2


@dispatch
def choose(x: Reader, n: int32) -> int32:
    return 1


@dispatch
def outer(f: Fn[[int32], int32], v: int32) -> int32:
    return f(v)


@dispatch
def outer(f: Fn[[float], int32], v: float) -> int32:
    return f(v) + 100


@dispatch
def outer_gen[T](f: Fn[[int32], T], v: int32) -> T:
    return f(v)


@dispatch
def outer_gen[T](f: Fn[[float], T], v: float) -> T:
    return f(v)


def main() -> None:
    print("dsel callback", select(score, 3))  # tpyc: ok
    print("dsel callback imported", select_dial(score_dial, 3))  # tpyc: ok
    print("dsel callback tie", pick(read, 3))  # tpyc: ok
    d = Dial(7)
    # Only the float candidate takes 2.5; its trial runs the Tagged variant.
    print("dsel lambda loser", outer(lambda x: choose(d, x), 2.5))  # tpyc: ok
    print("dsel lambda gen loser", outer_gen(lambda x: choose(d, x), 2.5))  # tpyc: ok
