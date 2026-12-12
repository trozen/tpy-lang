# A bound reaching `ValueType` through another type parameter (`U: T`) is
# no value bound for a plain stub: `T` may be a value class and `U` its
# reference subclass, which the `readonly[U]` implementation's callback
# would write (BUGS.md#overload-impl-readonly-unchecked).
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
def run[T: ValueType, U: T](base: T, x: U, visit: Callable[[U], None]) -> int32: ...  # tpyc: error(/stub parameter 'x' is not readonly, but the implementation declares it readonly/)
@overload
def run[T: ValueType, U: T](base: T, x: U, visit: Callable[[U], None], flag: int32) -> int32: ...
def run[T: ValueType, U: T](base: T, x: readonly[U], visit: Callable[[U], None], flag: int32 = 0) -> int32:
    visit(x)
    return flag


def main() -> None:
    c = Child(4)
    print(run(Point(1), c, increment), c.count)


main()
