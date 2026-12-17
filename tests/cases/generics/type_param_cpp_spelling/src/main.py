# A type parameter's C++ name is the compiler's own, so a parameter named
# like a C++ type, keyword, namespace or a name the printer invents, or a
# body local / genexpr target named like the parameter, keeps its meaning.
import asyncio
from enum import IntEnum, auto
from typing import Protocol
from tpy import dynamic, int8, int32


# C++ typedef name: the genexpr's `int32_t` counter stays the builtin type
def tp_int32_t[int32_t](x: int32_t) -> bool:
    return any(i == 200 for i in range(300))  # tpyc: ok


# the same, read by a genexpr in a nested def
def tp_int32_t_nested[int32_t](x: int32_t) -> bool:
    def inner() -> bool:
        return any(i == 200 for i in range(300))  # tpyc: ok
    return inner()


class Rate(IntEnum):
    A = 200


def one() -> Rate:
    return Rate.A


def ident[U](v: U) -> U:
    return v


# a type parameter named like a module enum a nested def's genexpr reads
def tp_rate[Rate](x: Rate) -> bool:
    def inner() -> bool:
        return any(ident(one()) == 200 for _ in range(1))  # tpyc: ok
    return inner()


# a `@dynamic` protocol's type parameter named like its adapter's own
# template parameter
@dynamic
class Reader[__tpy_Impl](Protocol):
    def read(self, x: __tpy_Impl) -> __tpy_Impl: ...


class Echo:
    def read(self, x: int32) -> int32:
        return x + 1


def through(r: Reader[int32]) -> int32:
    return r.read(4)  # tpyc: ok


# genexpr target named like the type parameter
def tp_target[T](x: T) -> int32:
    return sum(T for T in range(3))  # tpyc: ok


# local named like the type parameter
def tp_local[T](x: T) -> int32:
    T = 1  # tpyc: ok
    return T


# walrus target named like the type parameter
def tp_walrus[T](x: T) -> int32:
    if (T := 4) > 0:  # tpyc: ok
        return T
    return 0


# nested def named like the type parameter
def tp_nested_def[list](x: list) -> int32:
    def list() -> int32:  # tpyc: ok
        return 6
    return list()


# name the genexpr frame's state machine uses
def tp_state[S_INITIAL](x: S_INITIAL) -> int32:
    return sum(i for i in range(3))  # tpyc: ok


# name the async frame's poll uses
async def tp_waker[waker](x: waker) -> int32:  # tpyc: ok
    await asyncio.sleep(0)
    return 5


# C++ keyword
def tp_double[double](x: double) -> double:  # tpyc: ok
    return x


# C++ keyword that is also a module name here
def tp_auto[auto](x: auto) -> auto:  # tpyc: ok
    return x


# C++ namespace
def tp_std[std](ls: list[int32], x: std) -> int32:  # tpyc: ok
    return len(ls)


# a class's type parameter named like the C++ namespace, in a method whose
# list, comprehension and `str` the runtime spells under `std::`
class StdBox[std]:
    def count(self, x: std, xs: list[int32]) -> int32:
        ys = [v * 2 for v in xs]  # tpyc: ok
        s = str(ys[0])  # tpyc: ok
        return len(ys) + len(s)


# a genexpr capture's generated name, in a nested def
def tp_capture[F_xs](x: F_xs) -> int32:
    def inner() -> int32:
        xs = [9, 3]
        return sum(xs[i] for i in range(2))  # tpyc: ok
    return inner()


class tp_Pt:
    def __init__(self, v: int32) -> None:
        self.v = v


# a generic recursive alias named `T`: its wrapper's converting constructor
# takes a template parameter of the compiler's own name
type T[A] = A | list[T[A]]


def tp_alias_count[A](t: T[A]) -> int32:
    match t:  # tpyc: ok
        case list() as branches:
            return len(branches)
        case _:
            return 1


# user names starting `tp_` beside a type parameter keep theirs
def tp_user_names[T](x: T) -> int32:
    tp_T = tp_Pt(4)  # tpyc: ok
    return tp_T.v


def main() -> None:
    print("int32_t", tp_int32_t(int8(1)))
    print("int32_t nested", tp_int32_t_nested(int8(1)))
    print("rate", tp_rate(int8(1)))
    print("dynamic impl", through(Echo()))
    print("target", tp_target(1))
    print("local", tp_local(1))
    print("walrus", tp_walrus(1))
    print("nested def", tp_nested_def(1))
    print("state", tp_state(1))
    print("waker", asyncio.run(tp_waker(1)))
    print("double", tp_double(1.5))
    print("auto", tp_auto(1))
    print("std", tp_std([1, 2], 1))
    print("class std", StdBox[float]().count(1.5, [5, 6]))
    print("capture", tp_capture(1))
    print("user", tp_user_names(1))
    a: T[int32] = [1, 2]
    print("alias T", tp_alias_count(a))


main()
