# A returned `A | None` is stored, so a `B | None` is refused, as at a variable, a
# field and an element (BUGS.md#subclass-optional-at-base-optional-refused).
class A:
    n: int

    def __init__(self, n: int):
        self.n = n


class B(A):
    pass


def up(b: B | None) -> A | None:
    return b  # tpyc: error(/Type mismatch in return value: expected A \| None, got B \| None/)


def main() -> None:
    print(up(B(1)) is None)


main()
