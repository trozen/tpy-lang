# The owned local may be None in a `case A() | None` arm; the refused read is a
# known gap, not a checked read: BUGS.md#optional-use-refused-where-python-raises.
from tpy import Own, int32


class A:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


def find(n: int32) -> Own[A] | None:
    if n > 0:
        return A(n)
    return None


def main() -> None:
    m = find(2)
    match m:
        case A() | None:
            print(m.n)  # tpyc: error(/Cannot access field 'n' on type Own\[A\] \| None/)


main()
