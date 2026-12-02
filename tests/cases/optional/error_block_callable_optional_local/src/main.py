# A call through a `Callable` value hands back an Optional of its own, not a
# borrow; first bound inside a block it is refused, as an `Own[Rec | None]`
# call is (BUGS.md#callable-optional-result-forms), never a C++ error.
from typing import Callable
from tpy import Own, int32


class Rec:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


def make() -> Own[Rec | None]:
    return Rec(5)


def show(fn: Callable[[], Rec | None], flag: bool) -> None:
    if flag:
        hi = fn()  # tpyc: error(/decl\.opt_slot_source/)
        if hi is not None:
            print(hi.n)


show(make, True)
