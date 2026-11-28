# A candidate tried with a callback reads the declaration too: a generic
# function reference whose bound Gauge does not meet by declaration does not
# fit, and a lambda body's own selection runs the Tagged variant.
from tpy import Fn, dispatch, int32, readonly
from fixtures import Reader, Tagged
from provider import Gauge


class Meter:
    @readonly
    def read(self) -> int32:
        return 2


def read[T: Reader](x: T) -> int32:
    return x.read()


@dispatch
def callback(f: Fn[[Meter], int32], v: float) -> int32:
    return 2


@dispatch
def callback(f: Fn[[Gauge], int32], v: int32) -> int32:
    return 1


@dispatch
def choose(x: Tagged, n: float) -> int32:
    return 2


@dispatch
def choose(x: Reader, n: int32) -> int32:
    return 1


@dispatch
def outer[T](f: Fn[[int32], T], v: int32) -> T:
    return f(v)


@dispatch
def outer[T](f: Fn[[float], T], v: float) -> T:
    return f(v)


def main() -> None:
    # `read` at Gauge misses its bound by declaration: the Meter slot fits.
    print("callback", callback(read, 3))  # tpyc: ok
    g = Gauge(7)
    # The int32 candidate's lambda selects Tagged, which returns int32.
    print("lambda", outer(lambda x: choose(g, x), int32(3)))  # tpyc: ok
