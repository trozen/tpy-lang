# A generic class's own constant read by a default of a generator method, an
# async method (frames outside the class) and a nested generic class.
import asyncio
from typing import Final, Iterator
from tpy import int32


class Box[T]:
    K: Final[int32] = 4

    def __init__(self) -> None:
        pass

    def gen(self, x: int32 = K) -> Iterator[int32]:  # tpyc: ok
        yield x

    async def work(self, x: int32 = K) -> int32:  # tpyc: ok
        return x


class Outer:
    class Inner[T]:
        K: Final[int32] = 5
        v: int32 = K  # tpyc: ok

        def __init__(self) -> None:
            pass

        def get(self, x: int32 = K) -> int32:  # tpyc: ok
            return x


async def run(b: Box[int32]) -> None:
    print("frames-async", await b.work(), await b.work(1))


def main() -> None:
    b = Box[int32]()
    print("frames-gen", list(b.gen()), list(b.gen(1)), "twin", b.K)
    asyncio.run(run(b))
    a = Outer.Inner[int32]()
    print("frames-nested", a.v, a.get(), "twin", a.K)
