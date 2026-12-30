# `B | D` at `A | D` is refused with the line, though each member goes there: the
# conversion is not built yet (BUGS.md#union-to-other-member-set-unconverted).
class A:
    n: int

    def __init__(self, n: int):
        self.n = n


class B(A):
    pass


class D:
    k: int

    def __init__(self, k: int):
        self.k = k


def g(v: A | D) -> None:
    print(isinstance(v, D))


def f(p: B | D) -> None:
    g(p)  # tpyc: error(/not yet supported by C\+\+ code generation/)


def main() -> None:
    f(D(2))


main()
