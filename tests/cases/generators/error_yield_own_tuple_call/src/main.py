# The adjacent shape the borrow-form `yield <call>` relay must NOT claim: a
# callee whose tuple return is the STORAGE form (a per-element `Own`) hands
# back a temporary, so relaying it bare into the borrow-form yield slot would
# hand out pointers into storage that dies at the yield.
from typing import Iterator

from tpy import Own, int32


class P:
    x: int32

    def __init__(self, x: int32) -> None:
        self.x = x


def mk(i: int32) -> tuple[int32, Own[P]]:
    return (i, P(i))


# refused at the yield, as its def twin `return mk(0)` is refused at the return
def g() -> Iterator[tuple[int32, P]]:
    yield mk(0)  # tpyc: error(/Cannot yield local or temporary as tuple element 1/)


def main() -> None:
    for i, p in g():
        print("g", i, p.x)


main()
