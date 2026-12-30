# An operator refuses a `B | None` operand at `A | None`, though a method argument
# takes it (BUGS.md#operator-optional-operand-unwrapped).
class A:
    n: int

    def __init__(self, n: int):
        self.n = n


class B(A):
    pass


class Sum:
    def add(self, o: A | None) -> int:
        return 0 if o is None else o.n

    def __add__(self, o: A | None) -> int:
        return 0 if o is None else o.n


def f(s: Sum, p: B | None) -> None:
    print(s.add(p))
    print(s + p)  # tpyc: error(/Invalid operand types for '\+': Sum and B \| None/)


def main() -> None:
    f(Sum(), B(1))


main()
