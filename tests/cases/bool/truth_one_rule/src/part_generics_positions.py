# The truth test at each body position and through an open T, map and
# a typed callable slot: every one renders the one runtime test.
import asyncio
from typing import Callable, Final, Iterable, Iterator
from tpy import int32, error_return, ReturnException, Ptr, take_ptr
from fixtures import Plain, Flag, Bag

# module level: a literal argument still folds to a constant
TRUE_ONE: Final[bool] = bool(1)


class E(Exception, ReturnException):
    pass


class Probe:
    on: bool

    def __init__(self, f: Flag) -> None:
        # constructor
        self.on = bool(f)  # tpyc: ok

    def test[T](self, x: T) -> bool:
        # a generic method
        return bool(x)  # tpyc: ok


class Guard:
    def __enter__(self) -> "Guard":
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        pass


def gen(xs: list[Bag]) -> Iterator[bool]:
    # generator
    for b in xs:
        yield bool(b)  # tpyc: ok


async def coro(f: Flag) -> bool:
    # async
    await asyncio.sleep(0)
    return bool(f)  # tpyc: ok


@error_return(E)
def checked(f: Flag) -> bool:
    # @error_return body
    if not f:
        raise E()
    return bool(f)


def positions() -> None:
    print("pos module", TRUE_ONE)
    print("pos ctor", Probe(Flag(False)).on, Probe(Flag(True)).test(Bag(0)))
    print("pos gen", list(gen([Bag(0), Bag(1)])))
    print("pos async", asyncio.run(coro(Flag(True))))
    bags = [Bag(0), Bag(2)]
    print("pos comprehension", [bool(b) for b in bags], [b.n for b in bags if b])  # tpyc: ok
    f = Flag(False)

    def closure() -> bool:
        # closure over an enclosing local
        return bool(f)
    print("pos closure", closure())
    with Guard():
        print("pos with", bool(Plain(0)))
    try:
        print("pos try", bool(f))
    finally:
        print("pos finally", not f)
    try:
        print("pos error_return", checked(Flag(True)))
        checked(f)
    except E:
        print("pos error_return raised")
    match bags[0]:
        case Bag(n=0):
            print("pos match", bool(bags[0]))  # tpyc: ok
        case _:
            print("pos match other")


def apply(fn: Callable[[int32], bool], v: int32) -> bool:
    return fn(v)


def callables() -> None:
    # bool as a callable: map over records, a typed slot
    bags = [Bag(0), Bag(1)]
    print("gen map", list(map(bool, bags)), list(map(lambda b: bool(b), bags)))  # tpyc: ok
    print("gen slot", apply(bool, 0), apply(bool, 5))
    # a wide literal at bool's open parameter is passed as int (BigInt)
    print("gen wide", bool(5000000000))  # tpyc: warning(/passed as int \(BigInt\)/)


def my_all[T](xs: Iterable[T]) -> bool:
    for x in xs:
        # `not x` on an open T: the runtime test builtin all() runs
        if not x:  # tpyc: ok
            return False
    return True


def my_any[T](xs: Iterable[T]) -> bool:
    for x in xs:
        if x:  # tpyc: ok
            return True
    return False


def open_forms[T](x: T, y: T) -> str:
    # a ternary, `and` / `or` and a `while` head on an open T: the runtime
    # test, as `if` / `not` above
    a = "t" if x else "f"  # tpyc: ok
    b = "t" if x and y else "f"  # tpyc: ok
    c = "t" if x or y else "f"  # tpyc: ok
    n = 0
    while x and n < 1:  # tpyc: ok
        n += 1
    return a + b + c + str(n)


def my_filter[T](xs: Iterable[T]) -> Iterator[T]:
    for x in xs:
        if x:
            yield x


def lazy_twins() -> None:
    # filter(None) and its generator twin test each element when consumed:
    # both elements turn true after both iterators are created, so an eager
    # test would keep none
    flags = [Flag(False), Flag(False)]
    mine = my_filter(flags)
    builtin = filter(None, flags)  # tpyc: ok
    flags[0].on = True
    flags[1].on = True
    k = 0
    for _ in mine:
        k += 1
    j = 0
    for _ in builtin:
        j += 1
    print("twin lazy", k, j)


def is_some[T](x: T | None) -> bool:
    return x is not None


def ptr_twins() -> None:
    # a Ptr through an open T: present and the pointee's truth, in a user
    # generic and in any / all
    off = Flag(False)
    zero = 0
    pf = take_ptr(off)
    pz = take_ptr(zero)
    ps: list[Ptr[Flag]] = []
    ps.append(pf)
    print("twin ptr", truth_of(pf), truth_of(pz), any(ps), all(ps))  # tpyc: ok
    off.on = True
    print("twin ptr after", truth_of(pf), any(ps), all(ps))
    # a generic callback at filter / map over a list of Optionals
    xs: list[int32 | None] = [1, None, 3]
    print("twin is_some", len(list(filter(is_some, xs))), list(map(is_some, xs)))  # tpyc: ok


def truth_of[T](x: T) -> bool:
    return bool(x)


def twins() -> None:
    # all / any written in TPy over an open T agree with the builtins
    flags = [Flag(True), Flag(False)]
    bags = [Bag(1), Bag(0)]
    plains = [Plain(0), Plain(1)]
    strs = ["a", ""]
    opts: list[int32 | None] = [1, None]
    mixed: list[Flag | Bag] = [Flag(True), Bag(0)]
    nested: list[list[int32]] = [[1], []]
    print("twin flag", my_all(flags), all(flags), my_any(flags), any(flags))
    print("twin bag", my_all(bags), all(bags), my_any(bags), any(bags))
    print("twin plain", my_all(plains), all(plains), my_any(plains), any(plains))
    print("twin str", my_all(strs), all(strs), my_any(strs), any(strs))
    print("twin opt", my_all(opts), all(opts), my_any(opts), any(opts))
    print("twin union", my_all(mixed), all(mixed), my_any(mixed), any(mixed))
    print("twin nested", my_all(nested), all(nested), my_any(nested), any(nested))
    # the elements are the list's own: a later change shows in both tests
    flags[1].on = True
    nested[1].append(0)
    print("twin shared", my_all(flags), all(flags), my_all(nested), all(nested))


def main() -> None:
    positions()
    callables()
    print("open flag", open_forms(Flag(True), Flag(False)), open_forms(Flag(False), Flag(True)))
    print("open bag", open_forms(Bag(2), Bag(0)), open_forms(Bag(0), Bag(1)))
    print("open int", open_forms(3, 0), open_forms(0, 4))
    print("open str", open_forms("a", ""), open_forms("", "b"))
    twins()
    lazy_twins()
    ptr_twins()
