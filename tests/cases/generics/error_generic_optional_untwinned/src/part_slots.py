# The same refusal at the slots beside a result and a local: a yielded
# ternary, a callable's `T | None` result, and a coroutine object as the
# type argument.
from typing import Callable, Iterator
from tpy import int32, Fn, ValueType


class C:
    def __init__(self, n: int32) -> None:
        self.n = n


class A:
    def __init__(self, n: int32) -> None:
        self.n = n


def three() -> int32:
    return 3


def vt_yield[T: ValueType](x: T, c: bool) -> Iterator[T | None]:
    yield x if c else None


def via_cb[T](x: T) -> bool:
    f: Callable[[], T | None] = lambda: x
    return f() is None


def apply_opt[T](tag: T, fn: Fn[[], T | None]) -> bool:
    return fn() is None


def outer_fn[T](x: T) -> bool:
    return apply_opt(x, lambda: x)


def opt[T](x: T) -> T | None:
    return x


async def coro[T](x: T) -> T:
    return x


async def coro_arg() -> None:
    c = coro(1)
    print(opt(c) is None)  # tpyc: error(/'opt' does not yet support `T = Cancellable\[int32\]`/)


def main() -> None:
    # a ternary yielded at a bound: a Callable's trait form is the pointer
    cb: Callable[[], int32] = three
    for v in vt_yield(cb, True):  # tpyc: error(/'vt_yield' does not yet support `T = Callable\[\[\], int32\]` for its `T \| None` yielded value/)
        print(v is None)
    # a callable's `T | None` result, where `T | None` is no Optional of `T`
    print(via_cb(None))  # tpyc: error(/'via_cb' does not yet support `T = None` for its `T \| None` local 'f' result/)
    m: int32 | None = None
    print(outer_fn(m))  # tpyc: error(/'apply_opt' does not yet support `T = int32 \| None` for its `T \| None` parameter 'fn' result/)
    print(via_cb(3))  # an ordinary payload is not refused
    # a union holding None flattens like an Optional
    d: dict[str, A | C | None] = {"a": None}
    print(d.get("a") is None)  # tpyc: error(/'dict.get' does not yet support `V = None \| A \| C`/)
