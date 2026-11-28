# A method taking a `*args` pack of reference types is offered only
# `self: readonly[Self]`: `@readonly` would make the pack readonly too.
# Rule: docs/LANGUAGE_FEATURES.md "Const method auto-inference".
from tpy import int32, readonly


class Bag:
    n: int32

    def __init__(self) -> None:
        self.n = 1

    def fill(self, *outs: list[int32]) -> None:
        outs[0].append(self.n)


def use(b: readonly[Bag], xs: list[int32]) -> None:
    b.fill(xs)  # tpyc: error(/'Bag.fill' is not declared readonly -- if it does not write self, annotate 'self: readonly\[Self\]' \(its parameters stay writable\)$/)


use(Bag(), [0])
