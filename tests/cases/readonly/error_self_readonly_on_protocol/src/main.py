# `self: readonly[Self]` on a protocol requirement is refused, not dropped:
# a mutating implementation would run through it.
# Rule: docs/LANGUAGE_FEATURES.md "`self: readonly[Self]`".
from typing import Protocol, Self
from tpy import int32, readonly


class Counter(Protocol):
    def tick(self: readonly[Self]) -> int32: ...  # tpyc: error(/'self: readonly\[Self\]' is not supported on protocol methods yet/)


class Ticker:
    def __init__(self, n: int32) -> None:
        self.n = n

    def tick(self) -> int32:
        self.n += 1
        return self.n


def call(c: Counter) -> int32:
    return c.tick()


print(call(Ticker(2)))
