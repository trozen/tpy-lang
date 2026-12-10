# Returning a borrowing callable's result over a local would hand back a
# pointer into that local; refused as the def twin `return pick(loc)` is.
# Rule: docs/LANGUAGE_FEATURES.md "A callable's return reads as a `def`'s".
from tpy import Fn, int32


class Rec:
    def __init__(self, n: int32) -> None:
        self.n = n


def pick(r: Rec) -> Rec | None:
    return r


def bad(f: Fn[[Rec], Rec | None]) -> Rec | None:
    loc = Rec(1)
    # The subject: the result points into `loc`, destroyed at return.
    return f(loc)  # tpyc: error(/Cannot return local or temporary as 'Rec \| None'/)


def main() -> None:
    print(bad(pick) is None)


main()
