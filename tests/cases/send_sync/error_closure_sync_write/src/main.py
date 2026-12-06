# A closure that writes a capture it holds by value is not Sync: the copy is
# its own, so concurrent calls through a shared Sync[Callable] would race on it.
from tpy import int32, Sync
from typing import Callable


class P:
    x: int32

    def __init__(self) -> None:
        self.x = 0

    def bump(self) -> int32:
        self.x += 1
        return self.x


def invoke(f: Sync[Callable[[], int32]]) -> int32:
    first = f()
    return first + f()


def run() -> None:
    p = P()
    print(invoke(lambda: p.bump()))  # tpyc: error(/lambda at line 25 is not Sync: it holds its own copy of 'p' and its call to 'bump' may write it/)


run()
