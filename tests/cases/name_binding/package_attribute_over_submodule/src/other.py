from typing import Final
from tpy import int32

LIMIT: Final[int32] = 7


class C:
    K: Final[int32] = 7
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n

    class D:
        J: Final[int32] = 8


def who() -> str:
    return "other"
