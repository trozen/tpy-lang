# Copying a list copies its elements, which one with `__del__` does not
# allow.
from tpy import copy, int32


class Closes:
    k: int32

    def __init__(self, k: int32) -> None:
        self.k = k

    def __del__(self) -> None:
        print("close", self.k)


def main() -> None:
    xs = [Closes(1)]
    ys = copy(xs)  # tpyc: error(/list\[Closes\]/)
    print(len(ys))


main()
