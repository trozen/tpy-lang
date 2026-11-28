# Overload selection by declaration with the variant order fixed (Reader
# first, where CPython's dispatch stand-in would run it): only the
# provider's declaration decides. An operator's forward dunder met only by
# an undeclared readonly does not take the operand, and the reflected one
# answers (CPython runs __add__: BUGS.md#operator-annotation-refusal-acts-as-notimplemented).
# A class-shadowed bound and a readonly callable object's undeclared
# __call__ keep a variant out of the ranking the same way.
from typing import Protocol
from tpy import Fn, dispatch, dynamic, int32, readonly


class Reader(Protocol):
    @readonly
    def read(self) -> int32: ...


class Tagged(Protocol):
    def tag(self) -> int32: ...


# @dynamic: a structural protocol at an operator dunder's parameter fails the
# C++ build (BUGS.md#protocol-param-operator-dunder-friend-t).
@dynamic
class DynReader(Protocol):
    @readonly
    def read(self) -> int32: ...


class Plain:
    def read(self) -> int32:
        return 1

    def tag(self) -> int32:
        return 2

    def __radd__(self, other: "Left") -> int32:
        return 2


class Declared:
    @readonly
    def read(self) -> int32:
        return 1

    def tag(self) -> int32:
        return 2


class Left:
    def __add__(self, other: DynReader) -> int32:
        return other.read()


@dispatch
def select(x: Reader, n: int32) -> str:
    return "reader"


@dispatch
def select(x: Tagged, n: float) -> int32:
    return 2


class Service[T]:
    def __init__(self) -> None:
        pass

    @dispatch
    def __add__[T: Reader](self, n: int32) -> int32:
        return 1

    @dispatch
    def __add__(self, n: float) -> int32:
        return 2

    @dispatch
    def __contains__[T: Reader](self, n: int32) -> bool:
        return True

    @dispatch
    def __contains__(self, n: float) -> bool:
        return False


class Task:
    def __call__(self, n: int32) -> int32:
        return n

    def tag(self) -> int32:
        return 8


class DeclaredTask:
    @readonly
    def __call__(self, n: int32) -> int32:
        return n

    def tag(self) -> int32:
        return 8


@dispatch
def call_pick(f: Fn[[int32], int32], v: int32) -> int32:
    return f(v)


@dispatch
def call_pick(f: readonly[Tagged], v: float) -> int32:
    return 2


def run_task(t: readonly[Task]) -> None:
    # Task.__call__ is undeclared: a readonly Task is no Fn, Tagged runs.
    print("selection call object", call_pick(t, 3))  # tpyc: ok


def run_declared_task(t: readonly[DeclaredTask]) -> None:
    # DeclaredTask.__call__ is @readonly: the Fn variant runs.
    print("selection call object declared", call_pick(t, 3))  # tpyc: ok


@dispatch
def outer[T](f: Fn[[int32], T], v: int32) -> T:
    print("selection outer int")
    return f(v)


@dispatch
def outer[T](f: Fn[[float], T], v: float) -> T:
    print("selection outer float")
    return f(v)


def main() -> None:
    p = Plain()
    # Plain.read is undeclared: the Tagged variant runs.
    print("selection plain", select(p, 3))  # tpyc: ok
    # Declared.read is @readonly: the Reader variant runs.
    print("selection declared", select(Declared(), 3))  # tpyc: ok
    # The inner call's int32 result makes the int32 outer candidate fit.
    r = outer(lambda x: select(p, x) + 1, int32(3))  # tpyc: ok
    print("selection lambda", r)
    a = Left()
    # Left.__add__ does not take Plain by declaration: Plain.__radd__ runs.
    print("selection binop", a + p)  # tpyc: ok
    # Service[Plain] misses the int32 variant's class-shadowed bound by
    # declaration: the float variant runs; Service[Declared] meets it.
    print("selection shadowed op", Service[Plain]() + 3)  # tpyc: ok
    print("selection shadowed op declared", Service[Declared]() + 3)  # tpyc: ok
    # Membership ranks its dunder set the same way.
    print("selection shadowed in", 3 in Service[Plain]())  # tpyc: ok
    print("selection shadowed in declared", 3 in Service[Declared]())  # tpyc: ok
    run_task(Task())
    run_declared_task(DeclaredTask())
