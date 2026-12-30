# The `*args` pack stores its elements, so a `B | None` is refused, though a plain
# parameter takes it (BUGS.md#subclass-optional-at-base-optional-refused).
class A:
    n: int

    def __init__(self, n: int):
        self.n = n


class B(A):
    pass


def first(v: A | None) -> None:
    print(v is None)


def pack(*vs: A | None) -> None:
    print(len(vs))


def f(p: B | None) -> None:
    first(p)
    pack(p)  # tpyc: error(/Type mismatch in \*args element 0: expected A \| None, got B \| None/)


def main() -> None:
    f(B(1))


main()
