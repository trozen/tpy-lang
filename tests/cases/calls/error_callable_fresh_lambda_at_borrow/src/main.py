# A lambda building a new object at a concrete `Callable[[], Pt | None]`,
# whose result lends, is refused with the owning spelling.
# Rule: docs/LANGUAGE_FEATURES.md "A callable's return reads as a `def`'s".
from typing import Callable
from tpy import int32


class Pt:
    def __init__(self, x: int32) -> None:
        self.x = x


def main() -> None:
    # The subject: `Pt(2)` dies when the lambda returns.
    f: Callable[[], Pt | None] = lambda: Pt(2)  # tpyc: error(/this lambda builds a new Pt/)
    print(f() is not None)


main()
