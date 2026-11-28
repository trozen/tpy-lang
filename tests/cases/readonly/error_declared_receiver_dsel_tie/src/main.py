# A lambda body's selection by declaration decides which outer candidates
# its trial fits: with Gauge.read undeclared the inner call runs the Tagged
# variant, so both outer variants fit and the call is ambiguous.
# Rule: docs/LANGUAGE_FEATURES.md "Const method auto-inference".
from typing import Protocol
from tpy import Fn, dispatch, int32, readonly
from provider import Gauge


class Reader(Protocol):
    @readonly
    def read(self) -> int32: ...


class Tagged(Protocol):
    def tag(self) -> int32: ...


@dispatch
def select(x: Reader, n: int32) -> int32:
    return 1


@dispatch
def select(x: Tagged, n: float) -> int32:
    return 2


@dispatch
def outer[T](f: Fn[[int32], T], v: int32) -> T:
    return f(v)


@dispatch
def outer[T](f: Fn[[float], T], v: int32) -> T:
    return f(v)


def main() -> None:
    g = Gauge(7)
    print(outer(lambda x: select(g, x), int32(3)))  # tpyc: error(/Ambiguous overload for 'outer': multiple candidates match equally/)


main()
