# Inferred generic calls as their explicit twins: a callable parameter
# behind `Optional` or `Own` (function, method, constructor), a class at
# an open `Own` result, and lambdas whose body builds a generator
# expression -- one generator frame each, an overload trial's included, and
# a losing trial's frame never reaches the winner's copy checks.
from typing import Callable

from tpy import Fn, Own, dispatch, int32


def opt[T, H](x: T, c: Callable[[T], H] | None) -> H:
    assert c is not None
    return c(x)


def owned[T, H](x: T, c: Own[Callable[[T], H]]) -> H:
    return c(x)


class K:
    def opt[T, H](self, x: T, c: Callable[[T], H] | None) -> H:
        assert c is not None
        return c(x)


class Box2[T, H]:
    v: H

    def __init__(self, x: T, c: Callable[[T], H] | None) -> None:
        assert c is not None
        self.v = c(x)  # tpyc: warning(/may copy H/)


class C:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


def make[H](f: Callable[[int32], Own[H]]) -> Own[H]:
    return f(2)


def hc[T](f: Callable[[int32], T]) -> Callable[[int32], T]:
    return f


def hm[T, U](x: T, f: Callable[[T], U]) -> U:
    return f(x)


@dispatch
def pick[T, U](f: Fn[[T], U], xs: list[T]) -> U:
    return f(xs[0])


@dispatch
def pick[T, U](f: Fn[[T, T], U], xs: list[T]) -> U:
    return f(xs[0], xs[1])


class Pinned:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n

    def __del__(self) -> None:
        self.n = 0


@dispatch
def take[V](key: str, v: V) -> int32:
    xs: list[V] = []
    # A non-value `V` appended to an owned list is copied, so the generic
    # body warns as written, whichever instantiation runs it.
    xs.append(v)  # tpyc: warning(/may copy V/)
    return len(xs)


@dispatch
def take[V](key: int32, v: V) -> int32:
    return 1


@dispatch
def run_fn[U](fn: Fn[[int32], U]) -> U:
    return fn(2)


@dispatch
def run_fn[U](fn: Fn[[str], U]) -> U:
    return fn("a")


# The `str` trial's frame copies `val` (a `Pinned`, which cannot be
# copied); the `int32` overload wins, and its frame copies nothing.
def run_pinned[V](val: V) -> None:
    print("losing trial:",
          run_fn(lambda x: sum(take(x, val) for i in range(3)) + (x + 1)))


def main() -> None:
    # The callable inside `Optional` / `Own` types the lambda's parameter.
    print("optional:", opt(1, lambda x: x + 1))
    print("own:", owned(1, lambda x: x + 2))
    print("method:", K().opt(1, lambda x: x + 3))
    print("constructor:", Box2(1, lambda x: x + 4).v)
    # The class constructs the result the open `Own[H]` leaves to it.
    c = make(C)
    c.n += 1
    print("class:", c.n)
    # Each lambda's generator expression is one frame.
    f = hc(lambda x: sum(i for i in range(x)))
    print("genexpr:", f(4), hm(4, lambda x: sum(i for i in range(x))))
    bs: list[int32] = [1, 2]
    ys: list[int32] = [10, 20]
    print("trial:", pick(lambda a: a + sum(i + 1 for i in bs), ys))
    run_pinned(Pinned(3))
