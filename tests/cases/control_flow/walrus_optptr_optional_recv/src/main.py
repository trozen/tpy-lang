# A pointer-Optional walrus over an element of a not-proven container binds
# as the declaration `r = xs[0]` does, through the container's None check.
from tpy import int32


class Rec:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


def f(xs: list[Rec | None] | None) -> int32:
    # `xs` is not proven non-None: the element read is checked.
    if (r := xs[0]) is not None:  # tpyc: warning(/None access/)
        return r.n
    return 0


def bump(xs: list[Rec | None] | None) -> None:
    # A write through the target reaches the element: it aliases, not copies.
    if (r := xs[0]) is not None:  # tpyc: warning(/None access/)
        r.n += 10


def main() -> None:
    xs: list[Rec | None] = [Rec(4)]
    print(f(xs))
    bump(xs)
    r = xs[0]
    print("bump", r.n if r is not None else -1)


main()
