# A later value of a name holding a @nomove value moves into storage of its
# own: refused, offering a new name (LANGUAGE_FEATURES "Movability").
from tpy import int32, nomove


@nomove
class P:
    def __init__(self, n: int32) -> None:
        self.n = n


def show(p: P) -> None:
    print(p.n)


def rebind() -> None:
    z = P(1)
    show(z)
    z = P(3)  # tpyc: error(/cannot move a P into 'z' here: P is not movable .marked @nomove./)
    show(z)


def main() -> None:
    rebind()


main()
