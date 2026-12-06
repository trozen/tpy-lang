# A closure passing its captured copy inside a tuple to a Callable that may
# write it is not Sync: the tuple lends the copy, so concurrent calls race.
from tpy import int32, Sync
from typing import Callable


class P:
    x: int32

    def __init__(self) -> None:
        self.x = 0


def invoke(f: Sync[Callable[[], int32]]) -> int32:
    return f() + f()


def run(tw: Sync[Callable[[tuple[P, int32]], int32]]) -> None:
    p = P()

    def inner() -> int32:
        return tw((p, 1))
    print(invoke(inner), p.x)  # tpyc: error(/nested function 'inner' is not Sync: it holds its own copy of 'p' and its call to 'tw' may write it/)


def wt(t: tuple[P, int32]) -> int32:
    t[0].x += 1
    return t[0].x


run(wt)
