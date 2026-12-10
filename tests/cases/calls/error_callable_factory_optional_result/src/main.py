# A class used as a factory at a `Callable[[], Pt | None]` builds a new Pt
# where the Callable lends one; the refusal names `Own[Pt | None]`.
# Rule: docs/LANGUAGE_FEATURES.md "A callable's return reads as a `def`'s".
from typing import Callable
from tpy import int32


class Pt:
    x: int32

    def __init__(self) -> None:
        self.x = 1


def main() -> None:
    # The subject: the factory class at the borrowing Callable.
    c: Callable[[], Pt | None] = Pt  # tpyc: error(/'Pt' builds a new Pt, but Callable\[\[\], Pt \| None\] returns a borrow; declare Callable\[\[\], Own\[Pt \| None\]\]/)
    p = c()
    print(p is not None)


main()
