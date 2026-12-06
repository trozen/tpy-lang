# A closure passing one of two captured copies, picked by a condition, to a
# writing callee is not Sync: either copy may be written by concurrent calls.
from tpy import int32, Sync
from typing import Callable


class P:
    x: int32

    def __init__(self) -> None:
        self.x = 0


def invoke(f: Sync[Callable[[], int32]]) -> int32:
    return f() + f()


def bump(p: P) -> int32:
    p.x += 1
    return p.x


def run(flag: bool) -> None:
    p = P()
    q = P()
    print(invoke(lambda: bump(p if flag else q)))  # tpyc: error(/lambda at line \d+ is not Sync: it holds its own copy of 'p' and its call to 'bump' may write it/)


run(True)
