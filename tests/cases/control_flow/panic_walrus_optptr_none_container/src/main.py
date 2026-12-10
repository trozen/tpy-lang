# A pointer-Optional walrus over an element of a container that is None at
# run time: the container's None check panics before the element is read.
from tpy import int32


class Rec:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


def f(xs: list[Rec | None] | None) -> int32:
    # The checked element read of a None container.
    if (r := xs[0]) is not None:  # tpyc: warning(/None access/)
        return r.n
    return 0


def main() -> None:
    print(f(None))


main()
