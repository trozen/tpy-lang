# Plain `@overload` stubs over a readonly implementation parameter: a stub
# parameter readonly protects nothing in (a value) needs no `readonly`,
# judged at the stub, under the stub's own bounds.
from __future__ import annotations
from typing import Protocol, TypedDict, Unpack, overload
from tpy import Equatable, readonly, int32, ValueType


class Point(ValueType):
    def __init__(self, n: int32) -> None:
        self.n = n


class P:
    def __init__(self, n: int32) -> None:
        self.n = n


# A value record parameter of a method, the record defined before the
# class and after it.
class Early:
    @overload
    def read(self, x: Point) -> int32: ...  # tpyc: ok
    @overload
    def read(self, x: Point, k: int32) -> int32: ...
    @readonly
    def read(self, x: Point, k: int32 = 0) -> int32:
        return x.n + k


class Late:
    @overload
    def read(self, x: LatePoint) -> int32: ...  # tpyc: ok
    @overload
    def read(self, x: LatePoint, k: int32) -> int32: ...
    @readonly
    def read(self, x: LatePoint, k: int32 = 0) -> int32:
        return x.n + k


class LatePoint(ValueType):
    def __init__(self, n: int32) -> None:
        self.n = n


# The stub's own bound makes its `T` a value, though the implementation's
# `T` is unbounded.
@overload
def own_bound[T: ValueType](x: T) -> int32: ...  # tpyc: ok
@overload
@readonly
def own_bound[T](x: T, k: int32) -> int32: ...
@readonly
def own_bound[T](x: T, k: int32 = 0) -> int32:
    return k


# The enclosing class's bound makes the stub's `T` a value.
class Holder[T: ValueType]:
    @overload
    def pick(self, x: T) -> int32: ...  # tpyc: ok
    @overload
    @readonly
    def pick(self, x: P) -> int32: ...
    @readonly
    def pick(self, x: T | P) -> int32:
        return 1


# `U: T` with `T: ValueType` is no value bound: `T` may be a value class
# and `U` its reference subclass, so its stubs declare `readonly`
# (BUGS.md#overload-impl-readonly-unchecked).
@overload
def chain[T: ValueType, U: T](x: readonly[U]) -> int32: ...  # tpyc: ok
@overload
def chain[T: ValueType, U: T](x: readonly[U], k: int32) -> int32: ...
@readonly
def chain[T: ValueType, U: T](x: U, k: int32 = 0) -> int32:
    return k


# A parameter annotated `ValueType` is a value by declaration.
@overload
def tag(x: ValueType) -> int32: ...  # tpyc: ok
@overload
def tag(x: ValueType, k: int32) -> int32: ...
@readonly
def tag(x: ValueType, k: int32 = 0) -> int32:
    return k


# `ValueType` annotated as a part of an Optional is a value too, as the
# generic `T: ValueType` spelling is.
@overload
def score(x: ValueType | None) -> int32: ...  # tpyc: ok
@overload
def score(x: ValueType | None, k: int32) -> int32: ...
@readonly
def score(x: ValueType | None, k: int32 = 0) -> int32:
    if x is not None:
        return 1 + k
    return k


@overload
def score_g[T: ValueType](x: T | None) -> int32: ...  # tpyc: ok
@overload
def score_g[T: ValueType](x: T | None, k: int32) -> int32: ...
@readonly
def score_g[T: ValueType](x: T | None, k: int32 = 0) -> int32:
    if x is not None:
        return 1 + k
    return k


# A union of a `T: ValueType` and a scalar holds only values. (A union
# with a reference part needs `readonly` on the stub, as the tuple with
# one does: error_overload_impl_readonly_tuple_ref_part.) The class gives
# `T`: a call cannot infer it at a union yet
# (BUGS.md#generic-union-param-not-inferred).
class Either[T: ValueType]:
    @overload
    def read(self, x: T | int32) -> int32: ...  # tpyc: ok
    @overload
    def read(self, x: T | int32, k: int32) -> int32: ...
    @readonly
    def read(self, x: T | int32, k: int32 = 0) -> int32:
        return k


# A stub re-declaring the class's `T` with another bound keeps the
# class's `T: ValueType` too: a value.
class Rebound[T: ValueType]:
    @overload
    def f[T: Equatable](self, x: T) -> int32: ...  # tpyc: ok
    @readonly
    def f[T: ValueType](self, x: T, k: int32 = 0) -> int32:
        return k


# A protocol inheriting `ValueType` is no value bound (a reference class
# may satisfy it), so its stubs declare `readonly`
# (BUGS.md#overload-impl-readonly-unchecked).
class MyVal(ValueType, Protocol):
    @readonly
    def get(self) -> int32: ...


class Pt(ValueType):
    def __init__(self, n: int32) -> None:
        self.n = n

    @readonly
    def get(self) -> int32:
        return self.n


@overload
def sub_proto[T: MyVal](x: readonly[T]) -> int32: ...  # tpyc: ok
@overload
def sub_proto[T: MyVal](x: readonly[T], k: int32) -> int32: ...
@readonly
def sub_proto[T: MyVal](x: T, k: int32 = 0) -> int32:
    return x.get() + k


# A `**kwargs` pack of a `@readonly` implementation over `@readonly` stubs:
# the copies borrow `p`.
class Args(TypedDict):
    p: P


@overload
@readonly
def pack(k: int32, **kw: Unpack[Args]) -> int32: ...  # tpyc: ok
@overload
@readonly
def pack(k: str, **kw: Unpack[Args]) -> int32: ...
@readonly
def pack(k: int32 | str, **kw: Unpack[Args]) -> int32:
    return kw["p"].n


def main() -> None:
    print("value early", Early().read(Point(4)), Early().read(Point(4), 1))
    print("value late", Late().read(LatePoint(5)), Late().read(LatePoint(5), 1))
    p = P(7)
    print("value own bound", own_bound(1), own_bound(p, 2))
    print("value enclosing", Holder[int32]().pick(1), Holder[int32]().pick(p))
    print("value chain", chain(1), chain(1, 7))
    print("value annotation", tag(1), tag(2, 3))
    # A temporary at an Optional protocol parameter does not lower yet
    # (BUGS.md#temp-arg-at-optional-protocol-param-rejects).
    pt = Point(4)
    print("value optional annotation", score(None), score(pt, 3))
    no_pt: Point | None = None
    print("value optional generic", score_g(no_pt), score_g(pt, 3))
    print("value union", Either[Point]().read(pt, 5), Either[Point]().read(3))
    print("value rebound", Rebound[int32]().f(3))
    print("value sub proto", sub_proto(Pt(5)), sub_proto(Pt(5), 1))
    q = P(5)
    print("value pack", pack(0, p=q), pack("s", p=q))
    q.n = 6  # the copies borrowed `q`: the change shows through them
    print("value pack after", pack(0, p=q))
