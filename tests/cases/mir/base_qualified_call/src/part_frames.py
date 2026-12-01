# Base-qualified calls in a constructor body, an @auto_readonly pair and a generator frame
# (`__self.Acc::count()`).
from typing import Iterator

from tpy import auto_readonly, readonly


class Acc:
    log: list[int]

    def __init__(self, n: int) -> None:
        self.n = n
        self.log = [0]

    def note(self, k: int) -> None:
        self.log.append(k)

    @auto_readonly
    def logs(self) -> list[int]:
        return self.log

    @readonly
    def size(self) -> int:
        return self.n

    def count(self) -> Iterator[int]:
        i = 0
        while i < self.n:
            yield i
            i += 1


class Acc2(Acc):  # tpyc: warning(/Method 'Acc2.logs' hides 'Acc.logs'/) warning(/Method 'Acc2.count' hides 'Acc.count'/)  # expected static-dispatch warnings
    extra: list[int]

    # ctor body: both spellings after the base initializer
    def __init__(self, n: int) -> None:  # tpyc: mir(covered)
        super().__init__(n)
        self.extra = [-1]
        super().note(n)
        Acc.note(self, n + 1)

    # the override answers its own list, so a base call that reached it would see `extra`
    @auto_readonly
    def logs(self) -> list[int]:
        return self.extra

    # @auto_readonly: each clone calls the base clone of its own access
    @auto_readonly
    def base_logs(self) -> list[int]:  # tpyc: mir(covered)
        return super().logs()

    # generator frame: the receiver is the frame's `__self` (the frame's loop source is not
    # lowered by MIR)
    def count(self) -> Iterator[int]:  # tpyc: mir(uncovered /unsupported hoisted value/)
        for v in super().count():
            yield v * 10


    # generator reads: `yield super().size()` and its unbound twin
    def sizes(self) -> Iterator[int]:  # tpyc: mir(covered)
        yield super().size()

    def base_sizes(self) -> Iterator[int]:  # tpyc: mir(covered)
        yield Acc.size(self)


# the `@auto_readonly` const clone, reached through a readonly receiver
def show_logs(a: readonly[Acc2]) -> None:
    print("const clone:", a.base_logs())


def main() -> None:
    a = Acc2(3)
    a.base_logs().append(7)
    print("ctor:", a.log, a.logs())
    print("generator:", list(a.count()), list(a.sizes()), list(a.base_sizes()))
    show_logs(a)
