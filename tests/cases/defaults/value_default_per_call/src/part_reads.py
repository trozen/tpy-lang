# Reads of `Final` module constants as defaults: by bare name, through its
# module, a `str` one at a parameter viewing it and at an owning parameter,
# one imported by name, by `*` or through a re-export, and inside a
# constructor computed at each call. A protocol method's default stays a
# constant.
from math import *
from typing import Final, Protocol
from tpy import Own, int32, int64
import durs
import reexport
from durs import BASE, Dur

X: Final[int32] = 5
GREETING: Final[str] = "hi"


# bare name, through its module, and imported by name
def foo(a: int32 = X, n: int32 = durs.BASE, b: int32 = BASE) -> int32:  # tpyc: ok
    return a + n * 2 + b


# a `str` constant at a parameter that views it and at one owning its value
def show(s: str = GREETING, o: Own[str] = GREETING) -> str:  # tpyc: ok
    return f"{s}!{o}"


# a constant imported by `*`, and `Final`s as constructor arguments
def imported(t: float = tau, d: Dur = Dur(X), e: Dur = Dur(durs.BASE)) -> int64:  # tpyc: ok
    return d.ms + e.ms if t > 3.0 else -1


# a constant read through a module that re-exports it by name
def reexported(n: int32 = reexport.BASE, d: Dur = Dur(reexport.BASE)) -> int64:  # tpyc: ok
    return n + d.ms


class Stepper(Protocol):
    # a protocol method's default is a constant
    def step(self, by: int32 = 3) -> int32: ...  # tpyc: ok


class Counter:
    def __init__(self) -> None:
        pass

    def step(self, by: int32 = 1) -> int32:
        return by


def advance(s: Stepper) -> int32:
    return s.step()


def main() -> None:
    print("reads", foo(), advance(Counter()))
    print("str", show(), imported())
    print("reexport", reexported())
