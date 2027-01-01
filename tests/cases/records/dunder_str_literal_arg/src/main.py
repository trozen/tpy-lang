# `__eq__` with a `str` parameter, called by its name with literals.
from tpy import int32


class Box:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n

    def __eq__(self, other: str) -> bool:
        return self.n == len(other)


def main() -> None:
    b = Box(3)
    print(b.__eq__("abc"))  # tpyc: ok
    print(b.__eq__("no"))  # tpyc: ok


main()
