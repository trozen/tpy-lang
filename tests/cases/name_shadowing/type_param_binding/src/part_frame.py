# A generator expression inside a nested def of a generic is generic over
# every type parameter visible where it is written: it reads them, and takes
# values of their types, as one written directly in the generic does. No
# section reaches one through a nested generator: a nested def containing
# `yield` is a documented restriction (LANGUAGE_FEATURES.md, nested defs).
import asyncio
from typing import Iterator, Protocol, cast
from tpy import ReturnException, ValueType, error_return, int32


class T:
    pass


def equal[Q](a: Q, b: Q) -> int32:
    return 1 if a == b else 0


# a cast to the free generic's type parameter, not the module's class
def cast_read[T](xs: list[T]) -> int32:
    def inner() -> int32:
        return sum(1 for y in xs if cast(T, y) == y)  # tpyc: ok
    return inner()


# captured values of the type parameter: `equal` is called at it
def captured[U](v: U, w: U) -> int32:
    def inner() -> int32:
        return sum(equal(v, w) for _ in range(1))  # tpyc: ok
    return inner()


# a list literal of the type parameter, captured (`size_t` also names a C++
# type, which a frame not generic over the parameter would read)
class Box[E]:
    def pending[size_t: ValueType](self, v: size_t, w: size_t) -> int32:
        def inner() -> int32:
            xs = [v, w]
            return sum(equal(xs[0], xs[1]) for _ in range(1))  # tpyc: ok
        return inner()


# a repeated list of the type parameter, captured
def repeated[size_t](v: size_t, w: size_t, n: int32) -> int32:
    # right to warn: the list holds copies of `v` where CPython holds `v`
    rep: list[size_t] = [v] * n  # tpyc: warning(/each place gets its own copy of size_t if not a value type/)

    def inner() -> int32:
        return sum(equal(x, w) for _ in range(1) for x in rep)  # tpyc: ok
    return inner()


# a captured `list[U]`, iterated
def summed[U](xs: list[U]) -> int32:
    def inner() -> int32:
        return sum(1 for _ in xs)  # tpyc: ok
    return inner()


# a generic method of a generic class: the class's `E` and the method's `U`
class Bag[E]:
    v: E

    def __init__(self, v: E) -> None:
        self.v = v

    def both[U](self, xs: list[U]) -> int32:
        def inner() -> int32:
            return sum(1 for _ in xs) + sum(equal(self.v, self.v) for _ in range(3))  # tpyc: ok
        return inner()


class Fail(Exception, ReturnException):
    pass


# the outer generic is a generator
def gen_outer[U](v: U) -> Iterator[int32]:
    def inner() -> int32:
        return sum(equal(v, v) for _ in range(2))  # tpyc: ok
    yield inner()


# the outer generic is a coroutine
async def async_outer[U](v: U) -> int32:
    def inner() -> int32:
        return sum(equal(v, v) for _ in range(3))  # tpyc: ok
    await asyncio.sleep(0)
    return inner()


# the outer generic is an `@error_return` function
@error_return(Fail)
def err_outer[U](v: U) -> int32:
    def inner() -> int32:
        return sum(equal(v, v) for _ in range(4))  # tpyc: ok
    return inner()


# the genexpr sits in a comprehension in the nested def
def via_comprehension[U](v: U) -> int32:
    def inner() -> int32:
        return sum([sum(equal(v, v) for _ in range(k)) for k in range(4)])  # tpyc: ok
    return inner()


class Bumps(Protocol):
    def bump(self) -> None: ...


class Row:
    def __init__(self, v: int32) -> None:
        self.v = v

    def bump(self) -> None:
        self.v += 10


# the genexpr hands out the caller's reference elements, which the nested def
# mutates: the caller's rows see it (no copy into the frame)
def bump_all[R: Bumps](xs: list[R]) -> None:
    def inner() -> None:
        for r in (r for r in xs):  # tpyc: ok
            r.bump()
    inner()


class Bumper[E: Bumps]:
    def go[U: Bumps](self, xs: list[U], e: list[E]) -> None:
        def inner() -> None:
            for r in (r for r in xs):  # tpyc: ok
                r.bump()
            for q in (q for q in e):  # tpyc: ok
                q.bump()
        inner()


def main() -> None:
    print("frame cast", cast_read([1, 2]))
    print("frame captured", captured(1.25, 1.75))
    print("frame pending list", Box[int32]().pending(1.25, 1.75))
    print("frame list repeat", repeated(1.25, 1.75, 1))
    print("frame list", summed(["a", "b"]))
    print("frame class and method", Bag(1).both(["a", "b"]))
    print("frame generator", list(gen_outer(1.5)))
    print("frame async", asyncio.run(async_outer(1.5)))
    try:
        print("frame error_return", err_outer(1.5))
    except Fail:
        print("frame error_return failed")
    print("frame comprehension", via_comprehension(1.5))
    rows = [Row(1), Row(2)]
    bump_all(rows)
    Bumper[Row]().go(rows, rows)
    print("frame reference elements", rows[0].v, rows[1].v)
