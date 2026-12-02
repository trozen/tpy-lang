# Which values are Truthy (define __bool__, as in CPython), the truth test of
# a @dynamic protocol that declares __bool__, `not` on readonly, protocol and
# tuple values, the
# elements of a recursive union, and a Send-bounded parameter.
from enum import IntEnum
from typing import Protocol, Sized
from tpy import int32, dynamic, readonly, Truthy, Equatable, Send
from fixtures import Flag, Color, Mode


class Num(IntEnum):
    ZERO = 0
    ONE = 1


type Tree = int32 | list[Tree]


@dynamic
class Lit(Protocol):
    @readonly
    def __bool__(self) -> bool: ...


class Lamp:
    def __init__(self, on: bool) -> None:
        self.on = on

    @readonly
    def __bool__(self) -> bool:
        return self.on


def sized_truthy(x: Sized) -> bool:
    if isinstance(x, Truthy):
        return True
    return False


def eq_truthy(x: Equatable) -> bool:
    if isinstance(x, Truthy):
        return True
    return False


def needs[T: Truthy](x: T) -> bool:
    return x.__bool__()


class UserTruthy(Protocol):
    @readonly
    def __bool__(self) -> bool: ...


def user_param(x: UserTruthy) -> bool:
    return x.__bool__()


def user_bound[T: UserTruthy](x: T) -> bool:
    return x.__bool__()


def lit(x: Lit) -> bool:
    # the protocol's own __bool__ is the truth the erased value carries
    return bool(x)  # tpyc: ok


def ro_not(xs: readonly[list[int32]], d: readonly[dict[str, int32]], f: readonly[Flag]) -> str:
    return f"{not xs} {not d} {not f}"  # tpyc: ok


def not_admits(x: Sized, t: tuple[int32, int32], o: readonly[Flag | None]) -> str:
    # `not` admits what `bool()` and `if` admit: a structural protocol
    # value (its conformer's test), a tuple, a readonly Optional
    return f"{not x} {not t} {not o}"  # tpyc: ok


def trees(ts: list[Tree]) -> str:
    # each element of a recursive union is its active member's truth
    return f"{all(ts)} {any(ts)}"


class Both:
    def __bool__(self) -> bool:
        return False

    def __len__(self) -> int32:
        return 1


def sized_test(x: Sized) -> tuple[bool, int32]:
    # a structural protocol is its conformer: its own __bool__ first
    r = 1 if x else 0  # tpyc: ok
    return bool(x), r  # tpyc: ok


def sized_concat(x: str, y: str) -> tuple[bool, int32]:
    # a fresh str handed to the Sized parameter, as to its `T: Sized` twin
    return sized_test(x + y)  # tpyc: ok


class NoLen:
    @readonly
    def __bool__(self) -> bool:
        return True


class Empty:
    @readonly
    def __len__(self) -> int32:
        return 0


class RoBool(Protocol):
    @readonly
    def __bool__(self) -> bool: ...


class RoLen(Protocol):
    @readonly
    def __len__(self) -> int32: ...


def proto_union(x: RoBool | RoLen) -> int32:
    # a union of protocols: the argument's own test
    if x:  # tpyc: ok
        return 1
    return 0


def sendable(x: Send) -> int32:
    # a Send bound is checked by sema; it constrains no C++ template
    return 1


def truthy_types() -> None:
    # str has no __bool__; None, an IntEnum and an (int, Enum) member do
    print("proto isinstance", sized_truthy("a"), sized_truthy([1]), eq_truthy(None), eq_truthy(Num.ZERO), eq_truthy(Mode.ON), eq_truthy(Color.RED))  # tpyc: ok
    print("proto bound", needs(Num.ONE), needs(None), needs(Mode.OFF))  # tpyc: ok
    # a user protocol requiring only __bool__ takes them as Truthy does
    print("proto user", user_param(None), user_param(Num.ONE), user_bound(Num.ZERO), user_bound(None))  # tpyc: ok


def protocols() -> None:
    print("proto dynamic", lit(Lamp(True)), lit(Lamp(False)))
    print("proto readonly not", ro_not([], {"a": 1}, Flag(False)))
    print("proto not admits", not_admits(Both(), (1, 2), Flag(False)),
          not_admits([1], (0, 0), None), not_admits("", (3, 4), Flag(True)))
    zero: list[Tree] = [0, 1]
    mixed: list[Tree] = [1, [0]]
    print("proto tree", trees(zero), trees(mixed))
    print("proto send", sendable(Lamp(True)), sendable(3))  # tpyc: ok
    print("proto sized", sized_test(Both()), sized_test([1]))
    s = "abc"
    print("proto sized str", sized_test(""), sized_test(s),  # tpyc: ok
          sized_concat("a", "b"), sized_concat("", ""))
    nl = NoLen()
    em = Empty()
    print("proto union truth", proto_union(nl), proto_union(em))


def main() -> None:
    truthy_types()
    protocols()
