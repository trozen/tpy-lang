# A module global named like a class's `N: int` stays shadowed by the type
# parameter in every body, as in CPython's annotation scope.
import asyncio
from typing import Iterator

from tpy import int32

N = 999


class Shadowed[N: int]:
    cap: int32

    def __init__(self) -> None:
        self.cap = N  # tpyc: ok

    def m(self) -> int32:
        return N  # tpyc: ok

    def g(self) -> Iterator[int32]:
        yield N  # tpyc: ok

    def gexpr(self) -> int32:
        return sum(N for _ in range(2))  # tpyc: ok

    async def get(self) -> int32:
        return N  # tpyc: ok


def main() -> None:
    f = Shadowed[7]()
    print("shadow", N, f.cap, f.m(), list(f.g()), f.gexpr(), asyncio.run(f.get()))
