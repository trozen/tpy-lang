# An `async def __next__` is refused for good: a `for` never awaits
# `__next__` (CPython loops over coroutine objects), and async iteration is
# `__anext__` with `async for` (docs/LANGUAGE_FEATURES.md "User-Defined
# Iterators" rules).
from tpy import int32


class Ticker:
    n: int32

    def __init__(self) -> None:
        self.n = 0

    async def __next__(self) -> int32:  # tpyc: error(/async def __next__ is not supported on 'Ticker': a `for` calls __next__ without awaiting it/)
        return self.n


def main() -> None:
    print(Ticker().n)


main()
