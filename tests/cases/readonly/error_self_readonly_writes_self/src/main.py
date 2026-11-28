# A `self: readonly[Self]` method cannot write its receiver.
# Rule: docs/LANGUAGE_FEATURES.md "`self: readonly[Self]`".
from typing import Self
from tpy import readonly


class Counter:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    def bump(self: readonly[Self]) -> None:
        self.n += 1  # tpyc: error(/Cannot mutate readonly reference/)


def main() -> None:
    Counter(1).bump()


main()
