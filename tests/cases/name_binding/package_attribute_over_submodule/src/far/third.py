from typing import Final
from tpy import int32


class C:
    K: Final[int32] = 9
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n

    class D:
        J: Final[int32] = 10


def who() -> str:
    return "third"
