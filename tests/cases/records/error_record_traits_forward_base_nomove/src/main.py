# A base defined after its subclass, holding a class that holds a @nomove one:
# returning the base by move is refused (LANGUAGE_FEATURES.md "Movability
# trait + `@nomove`"), as when the classes come in definition order.
from tpy import Own, int32, nocopy, nomove


class X(B):
    def __init__(self, f: Own[F]) -> None:
        super().__init__(f)


@nomove
@nocopy
class G:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


class F:
    def __init__(self, g: Own[G]) -> None:
        self.g = g


class B:
    def __init__(self, f: Own[F]) -> None:
        self.f = f


def make() -> Own[B]:
    b = B(F(G(1)))
    return b  # tpyc: error(/cannot move into return type: B is not movable/)


def main() -> None:
    b = make()
    print("moved", b.f.g.n)


main()
