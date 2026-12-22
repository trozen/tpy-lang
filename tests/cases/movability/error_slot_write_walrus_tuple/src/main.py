# A tuple bound by `:=` in an if and rebound later moves into hoisted
# storage: refused when an element is @nomove ("Movability").
from tpy import int32, Own, nomove


@nomove
class P:
    def __init__(self, n: int32) -> None:
        self.n = n


def make(n: int32) -> tuple[Own[P], int32]:
    return (P(n), n)


def main() -> None:
    if (t := make(9))[1] > 0:  # tpyc: error(/cannot move a tuple.* into 't' here/)
        print(t[0].n)
    t = make(2)
    print(t[1])


main()
