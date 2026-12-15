# A method taking a @dynamic protocol (bare or `Send[...]`) before a
# defaulted parameter and a `*args` pack declares the pack's empty C++
# default, as a method without the protocol does: a binding's C++ calling
# it with the trailing arguments omitted builds. The same holds for a
# constructor taking an optional structural protocol before a `*args` pack
# or a `**kwargs` TypedDict: its zero-argument delegating constructor
# builds.
from typing import Protocol, TypedDict, Unpack
from tpy import Send, ValueType, dynamic, int32, make_default
from tpy.extern import cpp_template


@dynamic
class Pet(Protocol):
    def speak(self) -> int32: ...


class Dog(Pet):
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n

    def speak(self) -> int32:
        return self.n


class Counter:
    # The `*more` pack takes `= {}` beside a bare @dynamic parameter ...
    def count(self, p: Pet, start: int32 = 0, *more: int32) -> int32:
        return p.speak() + start + len(more)

    # ... and beside a `Send[...]` one.
    def count_send(self, p: Send[Pet], start: int32 = 0, *more: int32) -> int32:
        return p.speak() + start + len(more)


# The C++ calls pass the protocol and `start`, and no pack.
@cpp_template("({0}).count({1}, 10)")
def count_cpp(c: Counter, p: Dog) -> int32: ...


@cpp_template("({0}).count_send({1}, 20)")
def count_send_cpp(c: Counter, p: Dog) -> int32: ...


class Tick(ValueType):
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


class Reader(Protocol):
    def read(self) -> int32: ...


class Ticked:
    n: int32

    def __init__(self, t: Tick = Tick(17), r: Reader | None = None, *xs: int32) -> None:
        self.n = t.n + len(xs)


class Opt(TypedDict, total=False):
    a: int32


class Empty(TypedDict):
    pass


class Keyed:
    n: int32

    def __init__(self, r: Reader | None = None, **kw: Unpack[Opt]) -> None:
        self.n = 5 + kw.get("a", 0)


class EmptyKeyed:
    n: int32

    def __init__(self, r: Reader | None = None, **kw: Unpack[Empty]) -> None:
        self.n = 6


def main() -> None:
    c = Counter()
    d = Dog(3)
    print("pack-default", count_cpp(c, d), count_send_cpp(c, d))  # tpyc: ok
    # The delegating zero-argument constructor passes the `*xs` pack too.
    print("pack-default-ctor", make_default[Ticked]().n)  # tpyc: ok
    # ... and the `**kw` TypedDict, a `total=False` one or an empty one.
    print("kwargs-default-ctor", make_default[Keyed]().n, Keyed(a=2).n,  # tpyc: ok
          make_default[EmptyKeyed]().n)
