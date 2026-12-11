# A lambda handing back its own `Own[Rec]` parameter at a `Rec | None`
# borrow result would return a pointer into its own object.
# Rule: docs/LANGUAGE_FEATURES.md "A callable's return reads as a `def`'s".
from typing import Callable
from tpy import Own, int32


class Rec:
    def __init__(self, n: int32) -> None:
        self.n = n


def run(f: Callable[[Own[Rec]], Rec | None]) -> None:
    r = f(Rec(1))
    if r is not None:
        print(r.n)


def main() -> None:
    # The subject: `r` is the lambda's own, not the caller's.
    run(lambda r: r)  # tpyc: error(/Cannot return parameter 'r' \(the lambda's own object\) as 'Rec \| None'.*Own\[Rec \| None\]/)


main()
