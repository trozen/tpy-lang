# Inside a generic -- all / any / filter(None) included -- the TPy type is
# erased, so the C++ type answers a
# binding's truth: its `explicit operator bool`, else a `__bool__` member,
# else a free `__bool__` (its result converted), else a `__len__` member,
# else True. Where that differs from
# the stub's operation the answer is not CPython's; each line below pins the
# C++ answer beside the concrete one.
from typing import Any, Protocol
from tpy import dynamic, int32
from tpy.extern import native
from fixtures import Bag, Flag
from fixtures_std import (Text, Mixed, MixedPlain, DualOn, IntVec, Lit,
                          word)


def truth_of[T](x: T) -> bool:
    return bool(x)


def keep[T](xs: list[T]) -> int32:
    k = 0
    for _ in filter(None, xs):
        k += 1
    return k


def box[T](x: T) -> Any:
    return x


def any_of[T](xs: list[T]) -> bool:
    return any(xs)


def all_of[T](xs: list[T]) -> bool:
    return all(xs)


@native
class Dual2:
    on: bool

    @native("value")
    def __bool__(self) -> bool: ...


@native
class ConvOverBool:
    on: bool

    @native("value")
    def __bool__(self) -> bool: ...


@native
class IntFreeHost:
    n: int32


@dynamic
class DynBool(Protocol):
    def __bool__(self) -> bool: ...


def dyn_truth(x: DynBool) -> bool:
    return bool(x)


def main() -> None:
    empty = Bag()
    off = Flag(False)
    # C++ type answers in a generic: BUGS.md#native-truth-erased-in-generics
    print("open T:", bool(empty), truth_of(empty), bool(off), truth_of(off))  # tpyc: ok
    m = Mixed(False)
    # explicit operator bool before the incidental C++ __len__: agrees
    print("open T operator bool:", bool(m), truth_of(m))  # tpyc: ok
    ms = [Mixed(False), Mixed(True)]
    # C++ type answers in a generic: BUGS.md#native-truth-erased-in-generics
    print("generic filter(None):", keep(ms), keep([DualOn(False), DualOn(True)]))  # tpyc: ok
    plain = [MixedPlain(False), MixedPlain(True)]
    # C++ type answers in a generic: BUGS.md#native-truth-erased-in-generics
    print("generic filter(None), second binding:", keep(plain))  # tpyc: ok
    a = box(m)
    # C++ type answers in a generic: BUGS.md#native-truth-erased-in-generics
    print("Any boxed in a generic:", 1 if a else 0)  # tpyc: ok
    v = IntVec()
    l = Lit()
    # no truth dunder: True where the class is known
    # C++ type answers in a generic: BUGS.md#native-truth-erased-in-generics
    print("open T, no dunder:", bool(v), truth_of(v), bool(l), truth_of(l))  # tpyc: ok
    b = box(l)
    # C++ type answers in a generic: BUGS.md#native-truth-erased-in-generics
    print("Any boxed in a generic, no dunder:", "if" if b else "else")  # tpyc: ok
    t = word()
    # a binding declaring __bool__ is tested by its stub's call; at a
    # `T: Truthy` bound the C++ concept cannot see that call (an approved
    # build break): BUGS.md#native-renamed-method-invisible-to-concept
    print("Truthy bound:", bool(t), bool(Text()))  # tpyc: ok
    fs = [Flag(False)]
    # C++ type answers in a generic: BUGS.md#native-truth-erased-in-generics
    print("generic any / all:", any(fs), any_of(fs), all(fs), all_of(fs))  # tpyc: ok
    d = Dual2(False)
    # C++ type answers through a @dynamic adapter:
    # BUGS.md#native-truth-erased-in-generics
    print("dynamic adapter:", bool(d), dyn_truth(d))  # tpyc: ok
    cs = [ConvOverBool(False)]
    # the operator before the member: C++ type answers in a generic,
    # BUGS.md#native-truth-erased-in-generics
    print("generic filter(None), operator bool:", keep(cs))  # tpyc: ok
    hs = [IntFreeHost(0), IntFreeHost(2)]
    # the free C int result converts: BUGS.md#native-truth-erased-in-generics
    print("generic filter(None), free C int __bool__:", keep(hs))  # tpyc: ok
