# A comparison dunder declared @readonly(False) is refused at its def
# (LANGUAGE_FEATURES.md "Operators" / "Comparison": always readonly).
from tpy import int32, readonly


class Counted:
    v: int32
    hits: int32

    def __init__(self, v: int32) -> None:
        self.v = v
        self.hits = 0

    @readonly(False)
    def __eq__(self, other: readonly["Counted"]) -> bool:  # tpyc: error(/__eq__ must not modify its operands: comparison methods \(__eq__, __ne__, __lt__, __le__, __gt__, __ge__\) are always readonly; move the state change into a named method/)
        self.hits += 1
        return self.v == other.v


def main() -> None:
    a = Counted(1)
    print(a == Counted(1), a.hits)


main()
