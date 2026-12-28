# The rule of main.py wherever a comparison can stand. -1 beside 4294967295
# tells a comparison in int64 from one in uint32.
import asyncio
from typing import Iterator

from tpy import (ReturnException, error_return, float32, int32, int64, uint8,
                 uint32)

I: int32 = -1
U: uint32 = 4294967295
N: int64 = -1
module_level = N < U  # module-level statement  # tpyc: ok


def chained(i: int32, n: int64, u: uint32, x: float) -> None:
    print("chained", i <= n < u, 0 < u > n, i < x < u)  # tpyc: ok


def optional(o: int64 | None, u: uint32, h: int32 | None, y: float) -> None:
    print("optional", o == u, u == o, o != u, h == y, y != h)  # tpyc: ok
    if o is not None and h is not None:
        print("narrowed", o < u, u > o, h < y, h == o)  # tpyc: ok


# Element by element, each pair in its own type.
def tuples(i: int32, u: uint32, n: int64, x: float, b: uint8) -> None:
    print("tuple ==", (n, i) == (u, x), (u, x) != (n, i))  # tpyc: ok
    print("tuple <", (n, 1) < (u, 0), (u, i) >= (n, x))  # tpyc: ok
    print("tuple constants", (b, 0.5) == (300, x), (b, 1) < (300, 0))  # tpyc: ok
    print("tuple nested", ((i, b), n) == ((n, i), u))  # tpyc: ok


# A bool beside a float, a NaN too: equality, and the order through a cast. A
# constant is no NaN, so beside one the bool itself orders.
def tuple_bool(t: bool, x: float, y: float32) -> None:
    print("tuple bool ==", (t, 1) == (x, 1), (t, 1) != (y, 1))  # tpyc: ok
    print("tuple bool <", (float(t), 1) >= (x, 1), (y, 1) < (float(t), 2))  # tpyc: ok
    print("tuple bool constant", (t, 1) > (0.5, 1), (1.0, 1) <= (t, 0))  # tpyc: ok


def tuple_optional(a: tuple[uint8 | None, int32], b: tuple[int32, int64]) -> None:
    print("tuple optional", a == b, a == (300, 1))  # tpyc: ok


class Holder:
    n: int64
    below: bool

    def __init__(self, n: int64, u: uint32):
        self.n = n
        self.below = n < u  # constructor  # tpyc: ok

    def equals(self, u: uint32) -> bool:  # method
        return self.n == u  # tpyc: ok


def pick[T](item: T, n: int64, u: uint32) -> bool:  # body of a generic function
    return n < u  # tpyc: ok


def generator(n: int64, us: list[uint32]) -> Iterator[bool]:
    for u in us:
        yield n < u  # tpyc: ok


async def in_async(n: int64, u: uint32) -> bool:
    await asyncio.sleep(0)
    return n < u  # tpyc: ok


def comprehension(n: int64, us: list[uint32], y: float32) -> None:
    print("comprehension", [u for u in us if n < u], [y < u for u in [1.0, 2.5]])  # tpyc: ok


# A loop variable is no constant: it compares in its own type, an int32 or a
# float, in a tuple and a lookup too.
def loop_variables(n: int64, b: uint8, y: float32) -> None:
    for i in [1, -1, 300]:
        print("loop", i == n, i in (n,), (i, 1) == (n, 1), i in [n, 2], i == b, -i == n)  # tpyc: ok
    print("loop comprehension", [i for i in [1, -1] if i == n], [y == v for v in [0.5, 0.1]])  # tpyc: ok
    for t in [(1, 1), (-1, 1)]:
        print("loop tuple", t == (n, 1), t in [(n, 1)])  # tpyc: ok
    print("loop generator", list(i < n for i in [-2, 1]))  # tpyc: ok


def closure(n: int64, u: uint32) -> bool:
    def inner() -> bool:
        return n < u  # tpyc: ok

    return inner()


def in_try(n: int64, u: uint32) -> bool:
    try:
        return n < u  # tpyc: ok
    finally:
        assert u > n


def in_match(n: int64, u: uint32, kind: str) -> bool:
    match kind:
        case "guarded" if n < u:  # guard  # tpyc: ok
            return True
        case "body":
            return n < u  # body of an arm  # tpyc: ok
        case _:
            return False


class Scope:
    def __enter__(self) -> None:
        pass

    def __exit__(self, et, ev, tb) -> None:
        pass


def in_with(n: int64, u: uint32) -> None:
    with Scope():
        print("with", n < u)  # tpyc: ok


class Equal(Exception, ReturnException):
    pass


@error_return(Equal)
def in_error_return(n: int64, u: uint32) -> bool:
    if n == u:  # tpyc: ok
        raise Equal
    return n < u  # tpyc: ok


# The type of `k` is its stores', known only after the loop head is read.
def counter(u: uint32) -> int64:
    k = 0
    while k < u:  # tpyc: ok
        k = k + int64(2)
    return k


def main() -> None:
    print("module", module_level)
    chained(I, N, U, 0.5)
    optional(-1, 4294967295, 2, 2.0)
    optional(None, 1, None, 1.0)
    tuples(-1, 4294967295, -1, -1.0, 44)
    tuples(2, 7, 7, 2.0, 200)
    tuple_bool(True, float("nan"), float32(float("nan")))
    tuple_bool(True, 1.0, 0.5)
    tuple_bool(False, 0.5, 0.0)
    tuple_optional((44, 1), (44, 1))
    tuple_optional((None, 1), (300, 1))
    h = Holder(-1, 4294967295)
    print("class", h.below, h.equals(4294967295))
    print("generic", pick("a", -1, 4294967295))
    print("generator", list(generator(-1, [0, 4294967295])))
    print("async", asyncio.run(in_async(-1, 4294967295)))
    comprehension(-1, [0, 4294967295], 2.0)
    loop_variables(-1, 44, 0.5)
    print("closure", closure(-1, 4294967295), "try", in_try(-1, 4294967295))
    print("match", in_match(-1, 4294967295, "guarded"), in_match(-1, 4294967295, "body"))
    in_with(-1, 4294967295)
    try:
        print("error_return", in_error_return(-1, 4294967295))
        equal = in_error_return(7, 7)
        print("not reached", equal)
    except Equal:
        print("error_return equal")
    print("counter", counter(5))
