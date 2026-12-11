# Methods with a constant default before an empty pack or region, and a
# dataclass factory over a class whose constructor computes a default at
# each call.
import asyncio
from dataclasses import dataclass, field
from typing import Iterator, TypedDict, Unpack
from tpy import ValueType, int32


class Tk(ValueType):
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


class Opt(TypedDict, total=False):
    a: int32


class Packs:
    # generator / async methods: a constant default before an empty pack
    # or an all-optional region, called with no argument
    def gen(self, n: int32 = 3, *xs: int32) -> Iterator[int32]:  # tpyc: ok
        yield n + len(xs)

    async def coro(self, n: int32 = 3, **opts: Unpack[Opt]) -> int32:  # tpyc: ok
        return n + opts.get("a", 0)


class U:
    n: int32

    # a union parameter whose default is computed at each call
    def __init__(self, a: Tk | str = Tk(17)) -> None:  # tpyc: ok
        self.n = 0 if isinstance(a, str) else a.n

    def __eq__(self, o: 'U') -> bool:
        return self.n == o.n


@dataclass
class HoldsU:
    # spelled `U()`, the delegating constructor
    u: U = field(default_factory=U)  # tpyc: ok


def main() -> None:
    print("factory", HoldsU().u.n, HoldsU(U("x")).u.n)
    p = Packs()
    print("packs", list(p.gen()), list(p.gen(4, 1)), asyncio.run(p.coro()),
          asyncio.run(p.coro(a=2)))
