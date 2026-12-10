# Returning an owning `Callable`'s Optional result from a borrow-returning
# function is refused: the callable hands back an Optional of its own, which
# a `Rec | None` return would point into.
from typing import Callable
from tpy import Own, int32


class Rec:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


def make(r: Rec) -> Own[Rec | None]:
    return Rec(r.n + 1)


def apply_c(f: Callable[[Rec], Own[Rec | None]], x: Rec) -> Rec | None:
    return f(x)  # tpyc: error(/Cannot return local or temporary as 'Rec \| None'/)


print(apply_c(make, Rec(1)) is None)
