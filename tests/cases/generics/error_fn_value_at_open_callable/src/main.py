# An `Fn` value bound to a `Callable[[T], T | None]` in a generic body may
# return a borrow of its own state, which the Callable's result cannot.
# Rule: docs/LANGUAGE_FEATURES.md "A callable's return reads as a `def`'s".
from typing import Callable
from tpy import Fn, int32


class Rec:
    def __init__(self, n: int32) -> None:
        self.n = n


def fwd[T](f: Fn[[T], T | None], x: T) -> T | None:
    # The subject: the open result lends at a reference T.
    cb: Callable[[T], T | None] = f  # tpyc: error(/an Fn may return a borrow of its own state, and a borrow returned through Callable\[\[T\], T \| None\] must point into its arguments/)
    return cb(x)


def pick(r: Rec) -> Rec | None:
    return r


def main() -> None:
    a = Rec(1)
    print(fwd(pick, a) is a)


main()
