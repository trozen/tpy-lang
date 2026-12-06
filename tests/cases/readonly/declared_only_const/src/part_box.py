# An `Any` box reads its payload for reading only: the payload's
# `__index__` (implicitly readonly, like `__len__`) is called through it.
from typing import Any

from tpy import int32


class Index:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n

    def __index__(self) -> int32:
        return self.n


class AnyIndexLen:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n

    def __len__(self) -> Any:
        return Index(self.n)


def main() -> None:
    # The box's length read calls Index.__index__ on its payload.
    print("box index", bool(AnyIndexLen(0)), bool(AnyIndexLen(3)))  # tpyc: ok
