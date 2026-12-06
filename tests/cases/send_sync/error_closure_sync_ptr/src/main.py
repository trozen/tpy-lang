# A lambda handing a pointer to its captured copy to a callee that writes
# through it is not Sync, `@pure` included, as for the nested def twin.
from typing import Callable
from tpy import Ptr, Sync, int32, pure, take_ptr


class P:
    x: int32

    def __init__(self) -> None:
        self.x = 0


@pure
def poke(q: Ptr[P]) -> int32:
    q.x += 1
    return q.x


def invoke(f: Sync[Callable[[], int32]]) -> int32:
    return f() + f()


def run() -> None:
    p = P()
    print(invoke(lambda: poke(take_ptr(p))))  # tpyc: error(/is not Sync: it holds its own copy of 'p' and it stores into it/)


run()
