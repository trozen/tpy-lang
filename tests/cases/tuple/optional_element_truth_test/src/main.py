# A truth test of a tuple Optional element: presence, then the record's
# `__bool__`, as CPython's `bool()` of the element.
from tpy import int32


class Box:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n

    def __bool__(self) -> bool:
        return self.n > 0


def f(t: tuple[Box | None, int32]) -> None:
    # the subject: the element's truth test
    if t[0]:  # tpyc: ok
        print("yes")
    else:
        print("no")


def main() -> None:
    f((Box(1), 1))
    f((Box(0), 1))
    f((None, 1))


main()
