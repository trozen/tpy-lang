# A unary operator whose dunder writes its operand writes the lambda's
# captured copy, as a writing binary dunder does: the lambda is not Sync
# (LANGUAGE_FEATURES.md "Send/Sync"). `abs(c)` over a writing `__abs__`
# is the same call on `c`.
from typing import Callable
from tpy import Sync, int32, readonly


class Counter:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n

    @readonly(False)
    def __neg__(self) -> int32:
        self.n += 1
        return -self.n


def invoke(f: Sync[Callable[[], int32]]) -> int32:
    return f() + f()


def run() -> None:
    c = Counter(0)
    print(invoke(lambda: -c), c.n)  # tpyc: error(/lambda at line 27 is not Sync: it holds its own copy of 'c' and its call to '__neg__' may write it/)


run()
