# None at a `T | None` parameter from concrete callers, at every call form:
# the twin's spelling, or the trait's where the argument makes the two
# differ (a `readonly[C]`); and the sources a trait slot converts from.
from typing import Iterator, Optional
from tpy import int32, readonly, Fn, Ptr, ValueType, take_ptr
import fixtures
from fixtures import C, opt
from part_frame import take_none
from part_none import Picker, Taker, Two, gen_none


def concrete_rows(x: readonly[C], c: C) -> None:
    # concrete callers at every call form: a class, a `readonly[C]`, a
    # pending `str` literal and a `str` local
    s = "ab"
    print("none conc", take_none(c, None), Picker().pick(c, None),  # tpyc: ok
          Picker.spick(c, None), fixtures.mod_take(c, None),
          fixtures.ModStat.take(c, None), list(gen_none(c, None)))
    print("none conc ro", take_none(x, None),  # tpyc: ok
          Picker().pick(x, None), list(gen_none(x, None)),
          take_none("x", None), take_none(s, None))
    print("none conc static", Picker.spick(3, None),  # tpyc: ok
          Picker.spick(False, None), fixtures.mod_take(3, None),
          fixtures.ModStat.take(False, None))
    # (a concrete `Callable` or value-union payload is not yet right:
    # BUGS.md#none-arg-instantiated-trait-param)
    t = Taker[readonly[C]](x, None)  # a class instantiated at `readonly[C]`
    print("none conc ctor", t.seen, t.take(None))  # tpyc: ok


def concrete_ro_value(ri: readonly[int32], rb: readonly[bool], c: C) -> None:
    # a `readonly` value argument whose stored form is its plain form: None
    # is the twin's `std::nullopt`, beside a non-None call
    print("none conc ro value", take_none(ri, None),  # tpyc: ok
          take_none(rb, None), take_none(ri, 4))
    # a generic class's method with its own `U`: the call spells `U` alone,
    # the class argument stays on the class
    print("none conc two", Two[C].spick(1, None),  # tpyc: ok
          Two[int32].spick(c, None), Two[C]().pick(1, None),
          Two[int32]().pick(c, None))


def main() -> None:
    c = C(1)
    concrete_rows(c, c)
    concrete_ro_value(5, False, c)


# Sources a generic `T | None` slot converts from beside a value and an
# Optional: a `Ptr[T]`, a readonly payload through a frame walrus, a narrowed
# parameter as a ternary arm, a local first bound to None; and the truth test
# of the result at a record payload with `__len__` / `__bool__`.
class Sz(ValueType):
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n

    def __len__(self) -> int32:
        return self.n


class Bo(ValueType):
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n

    def __bool__(self) -> bool:
        return self.n > 1


def from_ptr[T](p: Ptr[T]) -> T | None:
    return p  # the pointer at a class, a copy of the pointee at a value  # tpyc: ok


def ptr() -> None:
    # a `Ptr[T]` source: the caller's object at a class, null is None
    c = C(1)
    r = from_ptr(take_ptr(c))
    if r is not None:
        r.n = 7
    n: int32 = 3
    pn: Ptr[int32] = take_ptr(n)
    none: Ptr[C] = None
    print("src ptr", c.n, from_ptr(pn), from_ptr(none) is None)


def ro_opt[T](x: readonly[T]) -> readonly[T] | None:
    return x


def show_ro[T](x: readonly[T] | None) -> bool:
    return x is not None


def ro_walrus[T](xs: readonly[list[T]]) -> Iterator[bool]:
    # a frame walrus holding a `readonly[T] | None`: the const trait field,
    # bound ahead since a frame walrus first binding it is refused
    p = ro_opt(xs[0])
    yield show_ro(p := ro_opt(xs[0]))  # tpyc: ok
    yield p is not None


def narrowed_arm[T](o: T | None, c: bool) -> T | None:
    if o is not None:
        return o if c else None  # the parameter whole, not its payload  # tpyc: ok
    return None


def none_first[T](x: T, c: bool) -> bool:
    if c:
        p = None
    else:
        p: T | None = x  # a None-started local's later declaration  # tpyc: ok
        if p is None:
            return True
    return False


def two_blocks[T](x: T, c: bool) -> bool:
    if c:
        p = opt(x)
        if p is None:
            return True
    if not c:
        p = opt(x)  # the same local declared again in another block  # tpyc: ok
        if p is None:
            return True
    return False


def check_ro(x: Optional[readonly[C]]) -> bool:
    return x is not None


def call_ro[T](cb: Fn[[Optional[readonly[T]]], bool],
               x: Optional[readonly[T]]) -> bool:
    return cb(x)  # the const form at a callback spelling it `Optional[...]`  # tpyc: ok


def main_sources() -> None:
    ptr()
    k = C(1)
    print("src ro cb", call_ro(check_ro, k), call_ro(check_ro, None))
    print("src ro walrus", list(ro_walrus([C(1)])), list(ro_walrus([2])))
    c = C(1)
    r = narrowed_arm(c, True)
    if r is not None:
        r.n = 9
    print("src arm", c.n, narrowed_arm(3, True), narrowed_arm(3, False),
          narrowed_arm(False, True))
    print("src none first", none_first(1, False), none_first(c, True),
          two_blocks(1, False), two_blocks(c, True))
    # the truth test of a record payload asks its `__len__` / `__bool__`
    print("src truthy", "t" if opt(Sz(0)) else "f", "t" if opt(Sz(2)) else "f",
          "t" if opt(Bo(1)) else "f", "t" if opt(Bo(2)) else "f")
