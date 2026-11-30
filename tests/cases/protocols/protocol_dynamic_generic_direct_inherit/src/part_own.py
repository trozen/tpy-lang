# An `Own[X]` argument of a `@dynamic` protocol base is not part of the
# protocol's identity: `Maker[Own[X]]` is the `Maker` a parameter names.
from typing import Protocol
from tpy import dynamic, Own


@dynamic
class Maker[R](Protocol):
    def make(self) -> R: ...


@dynamic
class Shape(Protocol):
    def area(self) -> int: ...


class Sq:
    def __init__(self, s: int) -> None:
        self.s = s

    def area(self) -> int:
        return self.s


class Wrap[T](Maker[Own[T]]):
    def __init__(self, v: Own[T]) -> None:
        self.v = v

    def make(self) -> Own[T]:
        # The field stays put, so handing it out copies where CPython hands
        # out the object itself: the warning is the visible difference.
        return self.v  # tpyc: warning(/may copy T into owned storage/)


class SM(Maker[Own[Shape]]):
    def make(self) -> Own[Shape]:
        return Sq(2)


def use(m: Maker[Own[Sq]]) -> None:
    print("own wrap use")


def use_shape(m: Maker[Own[Shape]]) -> None:
    print("own shape use", m.make().area())


def main() -> None:
    # a generic class's `Maker[Own[T]]` base at `T := Own[Sq]` and `T := Sq`
    w = Wrap[Own[Sq]](Sq(4))  # tpyc: ok
    use(w)
    w2 = Wrap[Sq](Sq(5))  # tpyc: ok
    use(w2)
    # `Maker[Own[Shape]]` over a `@dynamic` protocol holds the owned box
    m = SM()  # tpyc: ok
    use_shape(m)
    print("own shape make", m.make().area())
