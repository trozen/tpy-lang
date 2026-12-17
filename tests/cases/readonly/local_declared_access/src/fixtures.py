# Shared fixtures: a reference class, a finder lending a mutable element, an
# owning sink that writes what it takes, a readonly / mutating variant pair.
from tpy import Own, dispatch, int32, readonly


class A:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


def find(xs: list[A]) -> A | None:
    return xs[0] if xs else None


def take(x: Own[A]) -> int32:
    x.n += 100
    return x.n


class Pair:
    n: int32

    def __init__(self) -> None:
        self.n = 0

    @dispatch
    @readonly
    def m(self, x: int32) -> int32:
        return 2

    @dispatch
    @readonly(False)
    def m(self, x: int32) -> int32:
        self.n += 1
        return 1

    @dispatch
    @readonly
    def __getitem__(self, i: int32) -> int32:
        return 20

    @dispatch
    @readonly(False)
    def __getitem__(self, i: int32) -> int32:
        self.n += 1
        return 10

    @dispatch
    @readonly
    def __contains__(self, x: int32) -> bool:
        return True

    @dispatch
    @readonly(False)
    def __contains__(self, x: int32) -> bool:
        self.n += 1
        return False

