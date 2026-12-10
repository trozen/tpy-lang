# A call through an owning `Callable[[], Own[Rec | None]]` hands back an
# Optional of its own, not a borrow; first bound inside a block it is
# refused, as an `Own[Rec | None]` def's call is, never a C++ error.
from typing import Callable
from tpy import Own, int32


class Rec:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


def make() -> Own[Rec | None]:
    return Rec(5)


def show(fn: Callable[[], Own[Rec | None]], flag: bool) -> None:
    if flag:
        hi = fn()  # tpyc: error(/decl\.opt_slot_source/)
        if hi is not None:
            print(hi.n)


show(make, True)
