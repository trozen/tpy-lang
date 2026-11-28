# An `@overload` stub with a plain `self` keeps it under an implementation
# spelling `self: readonly[Self]`: that variant is refused on a readonly receiver.
# Rule: docs/LANGUAGE_FEATURES.md "`self: readonly[Self]`".
from typing import Self, overload
from tpy import int32, readonly


class Box:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n

    @overload
    def step(self: readonly[Self], x: int32) -> int32: ...
    @overload
    def step(self, x: str) -> int32: ...
    def step(self: readonly[Self], x: int32 | str) -> int32:
        return self.n


def use(b: readonly[Box]) -> int32:
    return b.step("a")  # tpyc: error(/Cannot call non-readonly method 'step' on readonly reference: 'Box.step' is not declared readonly/)


def main() -> None:
    print(use(Box(7)))


main()
