# A closure holding a capture by value may call a writing method on its own
# copy; the copy warning says the write stays in the closure.
from typing import Callable

from tpy import Sync


class Acc:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    def bump(self) -> int:
        self.n += 1
        return self.n

    def get(self) -> int:
        return self.n


def call(fn: Callable[[], int]) -> int:
    return fn()


def call_sync(fn: Sync[Callable[[], int]]) -> int:
    return fn()


def make() -> Callable[[], int]:
    c = Acc(10)

    # The moved capture is the closure's own: each call writes it.
    def step() -> int:
        return c.bump()  # tpyc: ok
    return step


def main() -> None:
    a = Acc(1)
    # A by-value capture written through an undeclared method (warned).
    print("closure write", call(lambda: a.bump()))  # tpyc: warning(/copies the object 'a'.*changes it makes are not seen outside it/)
    b = Acc(7)
    # An undeclared reader runs on the copy as well.
    print("closure read", call(lambda: b.get()))  # tpyc: warning(/copies the object 'b'/)
    # A closure that only reads its copy stays Sync.
    print("closure sync", call_sync(lambda: b.get()))  # tpyc: warning(/copies the object 'b'/)
    f = make()
    first = f()
    print("closure step", first, f())
