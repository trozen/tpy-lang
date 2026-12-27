# An Optional is copied with what it holds.
from tpy import copy, int32


class Closes:
    k: int32

    def __init__(self, k: int32) -> None:
        self.k = k

    def __del__(self) -> None:
        print("close", self.k)


def twice(d: Closes | None) -> None:
    e = copy(d)  # tpyc: error(/Cannot copy non-copyable type 'Closes \| None'/)
    print(e is None)


def main() -> None:
    twice(Closes(1))


main()
