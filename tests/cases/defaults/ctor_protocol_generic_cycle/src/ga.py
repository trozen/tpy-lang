from typing import Protocol
from tpy import int32, int64, make_default
import gb


class P(Protocol):
    def get(self) -> int32: ...


class Outer:
    class G[T]:
        x: int32

        # The zero-argument constructor passes the protocol's null.
        def __init__(self, p: P | None = None) -> None:  # tpyc: ok
            self.x = 7


def twice(n: int64) -> int64:
    return n * 2


def make() -> int32:
    return make_default[Outer.G[int32]]().x
