# max() over a record whose undeclared `__iter__` hands out a view copies its
# winner: a non-copyable one is refused, naming the `__iter__` to declare.
# Rule: docs/LANGUAGE_FEATURES.md "Const method auto-inference".
from tpy import Span, SpanIter, int32, nocopy, readonly


@nocopy
class Cell:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


class PlainBag:
    xs: list[Cell]

    def __init__(self) -> None:
        self.xs = [Cell(3), Cell(7)]

    @readonly
    def __span__(self) -> Span[readonly[Cell]]:
        return self.xs

    def __iter__(self) -> SpanIter[readonly[Cell]]:
        return SpanIter(self.__span__())


def key(x: readonly[Cell]) -> int32:
    return x.n


def run() -> None:
    bag = PlainBag()
    winner = max(bag, key=key)  # tpyc: error(/cannot copy non-copyable type 'Cell' into the result of 'max\(\.\.\.\)' -- if iterating writes nothing of the receiver, declare 'PlainBag.__iter__' @readonly to lend the element/)
    print(winner.n)


run()
