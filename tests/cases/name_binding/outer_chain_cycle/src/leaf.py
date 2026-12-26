from tpy import copy, int32


class list[T]:
    item: T

    def __init__(self, item: T) -> None:
        self.item = copy(item)


def seen() -> int32:
    return 7


step = 3
