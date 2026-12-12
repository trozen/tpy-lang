# Protocol conformance: a readonly parameter of a requirement and of its
# member is one declaration, spelled `@readonly` or `readonly[...]`.
from typing import Any, Protocol, Self, Callable
from tpy import readonly, int32, dispatch, dynamic, nocopy, Own


@nocopy
class Box:
    def __init__(self, n: int32) -> None:
        self.n = n


# Requirement spelled `readonly[...]` / spelled by `@readonly`.
class ShapeEx(Protocol):
    def area(self, b: readonly[Box]) -> int32: ...


class ShapeRo(Protocol):
    @readonly
    def area(self, b: Box) -> int32: ...


# Member spelled by `@readonly` / spelled `readonly[...]`.
class SqRo:
    @readonly
    def area(self, b: Box) -> int32:
        return b.n + 1


class SqEx:
    @readonly
    def area(self, b: readonly[Box]) -> int32:
        return b.n + 2


# A call through either requirement takes a readonly argument.
def area_ex(s: ShapeEx, b: readonly[Box]) -> int32:
    return s.area(b)  # tpyc: ok


def area_ro(s: ShapeRo, b: readonly[Box]) -> int32:
    return s.area(b)  # tpyc: ok


# A readonly parameter passes on through a bounded `T` receiver, either
# requirement spelling (a `@readonly` body needs a `@readonly` requirement:
# its receiver is readonly too).
def via_ex[S: ShapeEx](s: S, b: readonly[Box]) -> int32:
    return s.area(b)  # tpyc: ok


@readonly
def via_ro[S: ShapeRo](s: S, b: Box) -> int32:
    return s.area(b)  # tpyc: ok


# An implicitly readonly dunder meets a requirement spelled either way.
class AdderEx(Protocol):
    @readonly
    def __add__(self, o: readonly[Box]) -> int32: ...


class AdderRo(Protocol):
    @readonly
    def __add__(self, o: Box) -> int32: ...


class Acc:
    def __init__(self, k: int32) -> None:
        self.k = k

    def __add__(self, o: Box) -> int32:
        return self.k + o.n


def add_ex(a: AdderEx, b: Box) -> int32:
    return a.__add__(b)


def add_ro(a: AdderRo, b: Box) -> int32:
    return a.__add__(b)


# A receiver-only member whose tuple already holds its Box readonly meets a
# whole readonly tuple requirement as the element-readonly one (declared as
# bases: a call through the concept hits
# BUGS.md#protocol-concept-tuple-record-param-storage-form).
class SummerEx(Protocol):
    @readonly
    def total(self, x: readonly[tuple[int32, readonly[Box]]]) -> int32: ...


class SummerRo(Protocol):
    @readonly
    def total(self, x: tuple[int32, readonly[Box]]) -> int32: ...


class ReceiverOnlyEx(SummerEx):
    def total(self: readonly[Self], x: tuple[int32, readonly[Box]]) -> int32:  # tpyc: ok
        return x[0] + x[1].n


class ReceiverOnlyRo(SummerRo):
    def total(self: readonly[Self], x: tuple[int32, readonly[Box]]) -> int32:  # tpyc: ok
        return x[0] + x[1].n + 1


# A readonly Callable requirement: the member takes it bare under `@readonly`
# or spelled `readonly[...]`.
class Runs(Protocol):
    def run(self, f: readonly[Callable[[int32], int32]]) -> int32: ...


class RunRo:
    @readonly
    def run(self, f: Callable[[int32], int32]) -> int32:
        return f(4)


class RunEx:
    def run(self, f: readonly[Callable[[int32], int32]]) -> int32:
        return f(5)


def run(r: Runs) -> int32:
    return r.run(lambda x: x + 1)


# @dynamic: a readonly argument through the virtual, both spellings; the
# argument is the caller's object, so a write after the call shows.
@dynamic
class ReaderRo(Protocol):
    @readonly
    def read(self, b: Box) -> int32: ...


@dynamic
class ReaderEx(Protocol):
    def read(self, b: readonly[Box]) -> int32: ...


class Rd:
    @readonly
    def read(self, b: Box) -> int32:
        return b.n


class SubRo(ReaderRo):
    @readonly
    def read(self, b: Box) -> int32:
        return b.n + 10


class SubEx(ReaderEx):
    def read(self, b: readonly[Box]) -> int32:
        return b.n + 20


def read_ro(r: ReaderRo, b: readonly[Box]) -> int32:
    return r.read(b)  # tpyc: ok


def read_ex(r: ReaderEx, b: readonly[Box]) -> int32:
    return r.read(b)  # tpyc: ok


# A generic protocol's `T` at a plain requirement parameter, met by a
# readonly member (either spelling): the member takes a plain value too, so
# `T` binds to `Box` softly -- a readonly argument at `x: T` raises it to
# `readonly[Box]`, a mutable one keeps `Box`.
class Inspects[T](Protocol):
    def inspect(self, x: T) -> int32: ...


class Forwards[U](Protocol):
    def inspect(self, x: U) -> int32: ...


class InspRo:
    @readonly
    def inspect(self, x: Box) -> int32:
        return x.n + 30


class InspEx:
    def inspect(self, x: readonly[Box]) -> int32:
        return x.n + 40


def inspect_with[T](r: Inspects[T], x: T) -> int32:
    return r.inspect(x)


@dispatch
def pick[T](r: Inspects[T], x: T) -> int32:
    return r.inspect(x)


@dispatch
def pick(r: Any, x: readonly[Box]) -> int32:
    return -1


def inspect_ro_arg(b: readonly[Box]) -> str:
    return (f"{inspect_with(InspRo(), b)} {inspect_with(InspEx(), b)} "  # tpyc: ok
            f"{pick(InspRo(), b)} {pick(InspEx(), b)}")  # tpyc: ok


# Protocol to protocol: the source protocol's `U` is `readonly[Box]`.
def inspect_fwd(s: Forwards[readonly[Box]], b: readonly[Box]) -> int32:
    return inspect_with(s, b)  # tpyc: ok


# The same soft `T` when the requirement is readonly itself, by `@readonly`
# or spelled `readonly[T]`: `T` still types the caller's `x: T`.
class InspectsRo[T](Protocol):
    @readonly
    def inspect(self, x: T) -> int32: ...


class InspectsEx[T](Protocol):
    def inspect(self, x: readonly[T]) -> int32: ...


class InspBoth:
    @readonly
    def inspect(self, x: readonly[Box]) -> int32:
        return x.n + 50


def inspect_whole[T](r: InspectsRo[T], x: T) -> int32:
    return r.inspect(x)


def inspect_spelled[T](r: InspectsEx[T], x: T) -> int32:
    return r.inspect(x)


@dispatch
def pick_whole[T](r: InspectsRo[T], x: T) -> int32:
    return r.inspect(x)


@dispatch
def pick_whole(r: Any, x: readonly[Box]) -> int32:
    return -1


def inspect_ro_req(b: readonly[Box]) -> str:
    return (f"{inspect_whole(InspRo(), b)} {inspect_whole(InspBoth(), b)} "  # tpyc: ok
            f"{inspect_spelled(InspRo(), b)} {inspect_spelled(InspEx(), b)} "  # tpyc: ok
            f"{pick_whole(InspRo(), b)} {pick_whole(InspBoth(), b)}")  # tpyc: ok


# A pending generic receiver: a method's protocol argument binds `T` as
# the member spells it, as before the receiver settles
# (BUGS.md#pending-receiver-readonly-member-binds-as-spelled).
class Collector[T]:
    def make(self, r: Inspects[T]) -> Own[list[T]]:
        xs: list[T] = []
        return xs


def collect() -> str:
    c1 = Collector()
    ro: list[readonly[Box]] = c1.make(InspEx())  # tpyc: ok
    return f"{len(ro)}"


def main() -> None:
    b = Box(2)
    print("c01: area", area_ex(SqRo(), b), area_ex(SqEx(), b),
          area_ro(SqRo(), b), area_ro(SqEx(), b))
    print("c01: bound", via_ex(SqRo(), b), via_ro(SqEx(), b))
    print("c01: dunder", add_ex(Acc(1), b), add_ro(Acc(1), b))
    print("c01b: tuple", ReceiverOnlyEx().total((1, b)), ReceiverOnlyRo().total((1, b)))
    print("callable:", run(RunRo()), run(RunEx()))
    d = Box(6)
    alias = d
    print("dynamic:", read_ro(Rd(), d), read_ro(SubRo(), d),
          read_ex(Rd(), d), read_ex(SubEx(), d))
    # Written through another reference after the calls: the next read sees it.
    alias.n = 7
    print("dynamic: after write", read_ro(Rd(), d), read_ex(SubEx(), d))
    e = Box(1)
    print("infer: readonly arg", inspect_ro_arg(e),
          inspect_fwd(InspRo(), e), inspect_fwd(InspEx(), e))
    # A mutable argument keeps `T = Box`; the callee reads the caller's object.
    print("infer: mutable arg", inspect_with(InspRo(), e),  # tpyc: ok
          inspect_with(InspEx(), e))  # tpyc: ok
    e.n = 5
    print("infer: after write", inspect_ro_arg(e), inspect_with(InspEx(), e))
    print("infer: readonly requirement", inspect_ro_req(e))
    print("infer: pending receiver", collect())
