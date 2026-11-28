# A pointer local reseated from an element of a temporary list is refused: it
# would point into a list that dies with the statement (BUGS.md#rvalue-container-subscript-is-borrow).
from tpy import int32, Own


class P:
    def __init__(self, n: int32) -> None:
        self.n = n


def make_ps() -> Own[list[P]]:
    return [P(1), P(2)]


def reseat(a: P) -> None:
    x = a
    x = make_ps()[0]  # tpyc: error(/reseat\.borrow_source/)
    print(x.n)


def main() -> None:
    reseat(P(3))


main()
