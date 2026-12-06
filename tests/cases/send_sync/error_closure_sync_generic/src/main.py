# A lambda passing its captured copy to an open-`T` parameter is not Sync:
# the generic takes it as a mutable reference, as for the nested def twin.
from typing import Callable, Protocol
from tpy import Sync, int32


class Bumps(Protocol):
    def bump(self) -> int32: ...


class P:
    x: int32

    def __init__(self) -> None:
        self.x = 0

    def bump(self) -> int32:
        self.x += 1
        return self.x


def bump[T: Bumps](p: T) -> int32:
    return p.bump()


def invoke(f: Sync[Callable[[], int32]]) -> int32:
    return f() + f()


def run() -> None:
    p = P()
    print(invoke(lambda: bump(p)), p.x)  # tpyc: error(/is not Sync: it holds its own copy of 'p' and it stores into it/)


run()
