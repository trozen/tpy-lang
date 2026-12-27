# Meter: each operator, and the method `go`, has a readonly and a mutating
# variant; only the mutating one counts its runs. The readonly variant comes
# first because under CPython the `dispatch` stub runs the first one that takes
# the operands. Dial is the reverse, for objects that are not readonly.
from __future__ import annotations
from tpy import Own, dispatch, int32, readonly

# Runs of Meter's mutating variants, for an object no name reaches afterwards.
runs = [0]


class Meter:
    n: int32
    writes: int32

    def __init__(self, n: int32) -> None:
        self.n = n
        self.writes = 0

    @dispatch
    @readonly
    def __neg__(self) -> int32:
        return -self.n

    @dispatch
    @readonly(False)
    def __neg__(self) -> int32:
        self.writes += 1
        runs[0] += 1
        return -self.n

    @dispatch
    @readonly
    def __add__(self, k: int32) -> int32:
        return self.n + k

    @dispatch
    @readonly(False)
    def __add__(self, k: int32) -> int32:
        self.writes += 1
        runs[0] += 1
        return self.n + k

    @dispatch
    @readonly
    def __radd__(self, k: int32) -> int32:
        return k * 100 + self.n

    @dispatch
    @readonly(False)
    def __radd__(self, k: int32) -> int32:
        self.writes += 1
        runs[0] += 1
        return k * 100 + self.n

    @dispatch
    @readonly
    def __truediv__(self, k: int32) -> int32:
        return self.n * 10 + k

    @dispatch
    @readonly(False)
    def __truediv__(self, k: int32) -> int32:
        self.writes += 1
        runs[0] += 1
        return self.n * 10 + k

    @dispatch
    @readonly
    def __rtruediv__(self, k: int32) -> int32:
        return k * 100 + self.n

    @dispatch
    @readonly(False)
    def __rtruediv__(self, k: int32) -> int32:
        self.writes += 1
        runs[0] += 1
        return k * 100 + self.n

    @dispatch
    @readonly
    def go(self) -> int32:
        return self.n * 10

    @dispatch
    @readonly(False)
    def go(self) -> int32:
        self.writes += 1
        runs[0] += 1
        return self.n * 10


class Dial:
    writes: int32

    def __init__(self) -> None:
        self.writes = 0

    @dispatch
    @readonly(False)
    def __neg__(self) -> int32:
        self.writes += 1
        return -1

    @dispatch
    @readonly
    def __neg__(self) -> int32:
        return -1

    @dispatch
    @readonly(False)
    def go(self) -> int32:
        self.writes += 1
        return 10

    @dispatch
    @readonly
    def go(self) -> int32:
        return 10


def make(n: int32) -> Own[readonly[Meter]]:
    return Meter(n)
