from tpy import int32

first = 10
second = 20
third = 30


class Thing:
    def __init__(self, v: int32) -> None:
        self.v = v


def twice(n: int32) -> int32:
    return 2 * n
