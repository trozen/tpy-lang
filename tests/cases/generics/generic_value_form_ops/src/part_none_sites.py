# None at the remaining open-slot sites -- a container element (appended or
# stored by index), a walrus, a plain local, a frame local, a call argument,
# an owned default -- the element test `xs[0] is None` and a guarded
# `case None`, at a reference `T` (`Rec`) and at value ones (`int32`, `str`).
import asyncio
from typing import Iterator
from tpy import int32, Own, ValueType
from fixtures import Rec


# elem/<form>/fn: append to the caller's list, then the element test
def elems[T](xs: list[T | None]) -> str:
    xs.append(None)  # tpyc: ok
    return f"{xs[0] is None} {xs[1] is None}"  # tpyc: ok


# walrus/<form>/fn
def walrus[T](x: T) -> bool:
    y: T | None = x
    if (y := None) is None:  # tpyc: ok
        return True
    return False


# local/<form>/fn: a plain local declared None, then given the value
def local_none[T](x: T) -> str:
    y: T | None = None  # tpyc: ok
    first = y is None
    y = x
    return f"{first} {y is None}"


# local/<form>/gen: a frame local declared None
def gen_local[T](x: T) -> Iterator[bool]:
    y: T | None = None  # tpyc: ok
    yield y is None
    y = x
    yield y is None


# local/<form>/async: a coroutine frame local declared None
async def async_local[T](x: T) -> bool:
    y: T | None = None  # tpyc: ok
    await asyncio.sleep(0)
    return y is None


def take[T](y: T, x: T | None) -> bool:
    return x is None


# call/<form>/fn: None passed where the callee's `T` is the caller's
def pass_none[T](x: T) -> bool:
    return take(x, None)  # tpyc: ok


# setitem/<form>/fn, setkey/<form>/fn: an element stored None by index,
# read back through the caller's container. At an unbounded `T` the indexed
# store is refused (BUGS.md#generic-optional-setitem-refused).
def set_elem[T: ValueType](xs: list[T | None]) -> bool:
    xs[0] = None  # tpyc: ok
    return xs[0] is None


def set_key[T: ValueType](d: dict[str, T | None], k: str) -> bool:
    d[k] = None  # tpyc: ok
    return d[k] is None


# guard/<form>/fn: a guarded `case None` beside an unguarded one. At an
# unbounded `T` the guarded tier is refused
# (BUGS.md#generic-optional-guarded-match-refused).
def guarded[T: ValueType](x: T | None, flag: bool) -> int32:
    match x:
        case None if flag:  # tpyc: ok
            return 0
        case None:
            return 1
        case _:
            return 2


# own_outer/<form>/fn: the default of an owned `T | None`, handed back. A
# call at a class `T`, or passing a value for `x`, is refused
# (BUGS.md#own-open-optional-param-refused).
def own_in[T](y: T, x: Own[T | None] = None) -> Own[T | None]:  # tpyc: ok
    return x


def vgen[T: ValueType](y: T, x: T | None = None) -> Iterator[bool]:
    yield x is None


# call/<form>/gen: an explicit None at a generator's frame parameter, the
# callee's `T` the caller's. (`take[T](None)` names the callee's type
# argument, which CPython cannot call; tpyc/thir/test_open_none.py pins it.)
def vcall[U: ValueType](v: U) -> Iterator[bool]:
    for seen in vgen(v, None):  # tpyc: ok
        yield seen


class Calls[T]:
    def __init__(self) -> None:
        pass

    # shim/<form>/gen: a generator `__call__`, whose `operator()` shim
    # returns the generator itself, with an open `T | None` default
    def __call__(self, x: T | None = None) -> Iterator[bool]:  # tpyc: ok
        yield x is None


# shim/int/gen: the same shim on a non-generic class, so its `operator()`
# body is compiled without an instantiation (a call through a `Callable`
# slot is refused: BUGS.md#generator-at-callable-slot-unlowered)
class IntCalls:
    def __init__(self) -> None:
        pass

    def __call__(self, x: int32 | None = None) -> Iterator[bool]:  # tpyc: ok
        yield x is None


def main() -> None:
    r = Rec(1)
    recs: list[Rec | None] = [Rec(1)]
    print("elem/rec/fn", elems(recs), len(recs))
    nums: list[int32 | None] = [3]
    print("elem/int/fn", elems(nums), len(nums))
    strs: list[str | None] = ["s"]
    print("elem/str/fn", elems(strs), len(strs))
    print("walrus/rec/fn", walrus(r))
    print("walrus/int/fn", walrus(3))
    print("local/rec/fn", local_none(r))
    print("local/str/fn", local_none("s"))
    print("local/rec/gen", list(gen_local(r)))
    print("local/int/gen", list(gen_local(3)))
    print("local/rec/async", asyncio.run(async_local(r)))
    print("local/int/async", asyncio.run(async_local(3)))
    print("call/rec/fn", pass_none(r))
    print("call/str/fn", pass_none("s"))
    ints: list[int32 | None] = [1, 2]
    print("setitem/int/fn", set_elem(ints), ints)
    words: list[str | None] = ["a"]
    print("setitem/str/fn", set_elem(words), words)
    d: dict[str, int32 | None] = {"a": 1}
    print("setkey/int/fn", set_key(d, "a"), set_key(d, "b"), len(d))
    no_int: int32 | None = None
    print("guard/int/fn", guarded(no_int, True), guarded(no_int, False),
          guarded(3, True))
    no_str: str | None = None
    print("guard/str/fn", guarded(no_str, True), guarded(no_str, False),
          guarded("s", True))
    print("own_outer/int/fn", own_in(1) is None)
    print("own_outer/str/fn", own_in("s") is None)
    print("call/int/gen", list(vcall(3)))
    cr = Calls[Rec]()
    print("shim/rec/gen", list(cr()), list(cr(r)), list(cr.__call__()))
    ci = Calls[int32]()
    print("shim/int/gen", list(ci()), list(ci(2)), list(ci.__call__(None)))
    ic = IntCalls()
    print("shim/int/gen", list(ic()), list(ic(2)))
