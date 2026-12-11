# A reference-type default stays a constant: constructing a class that is
# a reference type is refused (one object per call would diverge from
# CPython's shared one), naming the type and the way out
# (LANGUAGE_FEATURES "Default parameter and field values").
from tpy import int64


class Bag:
    n: int64

    def __init__(self) -> None:
        self.n = 2


def total(b: Bag = Bag()) -> int64:  # tpyc: error(/'Bag' is a reference type \(use None/)
    return b.n


def main() -> None:
    print(total())


main()
