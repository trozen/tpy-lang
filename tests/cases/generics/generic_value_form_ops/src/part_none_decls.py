# None built at the type its destination is declared with, where that is not
# the plain trait form: an owned parameter cleared in place, a `@readonly`
# result (the const form), an `@error_return` result (its success payload),
# a nested def's result and a `ValueType` generator's yielded select arm; and
# an argument at a callee parameter a class argument, a frame capture, a
# readonly parameter or a `@pure` / `@readonly` callee spells, built at the
# callee's trait at the template argument the call emits
# (BUGS.md#none-arg-instantiated-trait-param).
import asyncio
from typing import Iterator
from tpy import (int32, Own, ValueType, readonly, pure, nocopy, nomove,
                 error_return, ReturnException)
from fixtures import Rec


@nomove
@nocopy
class Pin:
    def __init__(self, n: int32) -> None:
        self.n = n

    def __del__(self) -> None:
        pass


class Err(Exception, ReturnException):
    pass


# clear/<form>/fn: an owned slot disengages in place (an immovable payload
# has no assignment to take a fresh empty optional)
def clear[T](x: Own[T] | None) -> bool:
    x = None  # tpyc: ok
    return x is None


# An immovable payload reaches the owned parameter as a prvalue.
def no_pin() -> Own[Pin] | None:
    return None


# ro_ret/<form>/fn: the const result, returned and staged through `finally`
@readonly
def ro_ret[T](x: T) -> T | None:
    return None  # tpyc: ok


@readonly
def ro_ret_try[T](x: T) -> T | None:
    y: int32 = 0
    try:
        return None  # tpyc: ok
    finally:
        y = 1


# err_ret/<form>/fn: the success payload of an `@error_return` result
@error_return(Err)
def err_ret[T: ValueType](x: T) -> T | None:
    return None  # tpyc: ok


# nested/<form>/fn: a nested def's result in a generic body
def nested_ret[T](x: T) -> bool:
    def inner(c: bool) -> T | None:
        return None  # tpyc: ok
    return inner(True) is None


# yield_pick/<form>/gen: a select arm yielded, and a bare None yielded
def yield_pick[T: ValueType](x: T, c: bool) -> Iterator[T | None]:
    yield x if c else None  # tpyc: ok
    yield None  # tpyc: ok


class Box[T]:
    def __init__(self) -> None:
        pass

    def take(self, x: T | None) -> bool:
        return x is None

    def ro_take(self, x: readonly[T | None]) -> bool:
        return x is None

    @readonly
    def ro_gen(self, x: T | None) -> Iterator[bool]:
        yield x is None


class VBox[T: ValueType]:
    def __init__(self) -> None:
        pass

    def vgen(self, x: T | None) -> Iterator[bool]:
        yield x is None

    async def vasync(self, x: T | None) -> bool:
        return x is None


def ro_take[T](y: T, x: readonly[T | None]) -> bool:
    return x is None


@pure
def pure_gen[T](y: T, x: T | None) -> Iterator[bool]:
    yield x is None


@readonly
async def ro_coro[T](y: T, x: T | None) -> bool:
    return x is None


# arg/<form>/<pos>: None at a callee parameter the class argument, the frame
# or the callee's const spells (the trait at the caller's type argument)
def take_ro[T](b: Box[readonly[T]]) -> bool:
    return b.take(None)  # tpyc: ok


# arg_ro/<form>/<pos>: a readonly parameter takes the const trait
def ro_arg_fn[U](u: U) -> bool:
    return ro_take(u, None)  # tpyc: ok


def ro_arg_method[U](b: Box[U]) -> bool:
    return b.ro_take(None)  # tpyc: ok


# arg_nested/<form>/method: the class argument is itself a class over `U`
def take_list[U](b: Box[list[U]]) -> bool:
    return b.take(None)  # tpyc: ok


def take_box[U](b: Box[Box[U]]) -> bool:
    return b.take(None)  # tpyc: ok


def ro_gen_arg[U](b: Box[U]) -> Own[list[bool]]:
    return list(b.ro_gen(None))  # tpyc: ok


def vgen_arg[U: ValueType](b: VBox[U]) -> Own[list[bool]]:
    return list(b.vgen(None))  # tpyc: ok


def pure_gen_arg[U](u: U) -> Own[list[bool]]:
    return list(pure_gen(u, None))  # tpyc: ok


async def vasync_arg[U: ValueType](b: VBox[U]) -> bool:
    return await b.vasync(None)  # tpyc: ok


async def ro_coro_arg[U](u: U) -> bool:
    return await ro_coro(u, None)  # tpyc: ok


async def amain() -> None:
    print("arg/int/async", await vasync_arg(VBox[int32]()))
    print("arg/str/async", await vasync_arg(VBox[str]()))
    print("arg/rec/async", await ro_coro_arg(Rec(1)))
    print("arg/int/async", await ro_coro_arg(2))


def main() -> None:
    print("clear/pin/fn", clear(no_pin()))
    print("clear/int/fn", clear(3))
    r = Rec(1)
    print("ro_ret/rec/fn", ro_ret(r) is None, ro_ret_try(r) is None)
    print("ro_ret/int/fn", ro_ret(1) is None, ro_ret_try(1) is None)
    try:
        print("err_ret/int/fn", err_ret(1) is None)
        print("err_ret/str/fn", err_ret("s") is None)
    except Err:
        print("err_ret/error")
    print("nested/rec/fn", nested_ret(r))
    print("nested/int/fn", nested_ret(1))
    print("yield_pick/int/gen", list(yield_pick(1, True)),
          list(yield_pick(1, False)))
    print("yield_pick/str/gen", list(yield_pick("s", True)),
          list(yield_pick("s", False)))
    print("arg/rec/method", take_ro(Box[readonly[Rec]]()))
    print("arg/rec/gen", ro_gen_arg(Box[Rec]()))
    print("arg/int/gen", ro_gen_arg(Box[int32]()), vgen_arg(VBox[int32]()))
    print("arg/str/gen", vgen_arg(VBox[str]()))
    print("arg_ro/rec/fn", ro_arg_fn(r), "arg_ro/int/fn", ro_arg_fn(2))
    print("arg_ro/rec/method", ro_arg_method(Box[Rec]()),
          "arg_ro/str/method", ro_arg_method(Box[str]()))
    print("arg_nested/int/method", take_list(Box[list[int32]]()),
          take_box(Box[Box[int32]]()))
    print("arg_nested/rec/method", take_list(Box[list[Rec]]()))
    print("arg/rec/pure", pure_gen_arg(r))
    print("arg/int/pure", pure_gen_arg(2))
    asyncio.run(amain())
