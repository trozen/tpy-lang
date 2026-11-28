# A receiver-only method meets a `@readonly` requirement when each other
# parameter already is what `@readonly` makes it: here a tuple whose one
# reference element is `readonly[...]`, as its `@readonly` twin does.
from typing import Protocol, Self
from tpy import dynamic, int32, readonly


class Box:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


@dynamic
class Summer(Protocol):
    @readonly
    def total(self, x: tuple[int32, readonly[Box]]) -> int32: ...


class Declared(Summer):
    @readonly
    def total(self, x: tuple[int32, readonly[Box]]) -> int32:
        return x[0] + x[1].n


class ReceiverOnly(Summer):
    def total(self: readonly[Self], x: tuple[int32, readonly[Box]]) -> int32:  # tpyc: ok
        return x[0] + x[1].n


def main() -> None:
    b = Box(2)
    d = Declared()
    r = ReceiverOnly()
    p1: Summer = d
    p2: Summer = r
    print("conformance:", p1.total((1, b)), p2.total((1, b)))
