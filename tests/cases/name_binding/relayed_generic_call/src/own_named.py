# A class and an alias spelled like everyday variables.
from tpy import int32

type groups = dict[str, int32]


class row[T]:
    items: list[T]

    def __init__(self) -> None:
        self.items = []

    def size(self) -> int32:
        return len(self.items)

    @staticmethod
    def zero() -> int32:
        return 0


def inc(n: int32) -> int32:
    return n + 1
