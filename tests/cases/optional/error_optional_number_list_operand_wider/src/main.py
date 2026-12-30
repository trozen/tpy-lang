# A list bound to a name is no operand of an operator taking a wider Optional list, while
# one written there is (docs/LANGUAGE_FEATURES.md "Implicit widening").
from tpy import int32, int64


class Total:
    n: int32

    def __init__(self) -> None:
        self.n = 1

    def __add__(self, o: list[int64 | None]) -> int32:
        return self.n + len(o)


def f(p: int32 | None) -> None:
    print(Total() + [p])
    xs = [p]
    print(Total() + xs)  # tpyc: error(/Invalid operand types for '\+': Total and list\[int32 \| None\]/)


def main() -> None:
    f(7)


main()
