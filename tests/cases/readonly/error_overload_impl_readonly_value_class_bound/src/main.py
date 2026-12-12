# A value class bound is no value bound for a plain stub: a reference
# subclass satisfies `T: Point`, and the `readonly[T]` implementation's
# callback would write it. Refuses valid Python:
# BUGS.md#overload-impl-readonly-unchecked.
from typing import Callable, overload
from tpy import ValueType, readonly, int32


class Point(ValueType):
    def __init__(self, x: int32) -> None:
        self.x = x


class Child(Point):
    count: int32

    def __init__(self, x: int32) -> None:
        super().__init__(x)
        self.count = 0


def increment(c: Child) -> None:
    c.count += 1


@overload
def run[T: Point](x: T, visit: Callable[[T], None]) -> int32: ...  # tpyc: error(/stub parameter 'x' is not readonly, but the implementation declares it readonly/)
@overload
def run[T: Point](x: T, visit: Callable[[T], None], flag: int32) -> int32: ...
def run[T: Point](x: readonly[T], visit: Callable[[T], None], flag: int32 = 0) -> int32:
    visit(x)
    return flag


def main() -> None:
    c = Child(4)
    print(run(c, increment), c.count)


main()
