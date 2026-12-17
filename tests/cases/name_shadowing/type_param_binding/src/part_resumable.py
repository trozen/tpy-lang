# Resumable positions: a generator, a coroutine and a generator expression
# (directly in the generic, in a nested def of a function and of a method)
# find the type parameter, not the module's binding.
import asyncio
from typing import Iterator, cast
from tpy import int32


def T() -> int32:
    return 100


# generator
def gen[T](x: T) -> Iterator[T]:
    yield cast(T, x)  # tpyc: ok


# async
async def coro[T](x: T) -> T:
    return cast(T, x)  # tpyc: ok


# genexpr, directly in the generic
def direct[T](xs: list[T]) -> int32:
    return sum(1 for y in xs if cast(T, y) == y)  # tpyc: ok


# genexpr in a nested def of a free generic, naming no type parameter
def nested[T](x: T) -> int32:
    def inner() -> int32:
        return sum(i for i in range(4))  # tpyc: ok
    return inner()


# genexpr in a nested def of a method: the class's type parameter
class Bag[T]:
    def count(self, xs: list[T]) -> int32:
        def inner() -> int32:
            return sum(1 for y in xs if cast(T, y) == y)  # tpyc: ok
        return inner()


def main() -> None:
    print("generator", list(gen(3)))
    print("async", asyncio.run(coro(4)))
    print("genexpr", direct([1, 2]))
    print("genexpr nested free", nested(0))
    print("genexpr nested", Bag[int32]().count([1, 2, 3]))
    print("module", T())
