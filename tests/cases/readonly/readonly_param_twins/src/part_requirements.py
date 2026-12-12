# Protocol requirements read every parameter as declared: inference, the
# receiver-only check, @dynamic slots and calls through a requirement treat
# `@readonly` and `readonly[...]` as one declaration.
from typing import Protocol, Self
from tpy import readonly, int32, dynamic, nocopy, Own, Send


@nocopy
class Box:
    def __init__(self, n: int32) -> None:
        self.n = n


# A `@readonly` caller passes its own parameter through a @dynamic
# `@readonly` requirement; the argument is the caller's object.
@dynamic
class Looker(Protocol):
    @readonly
    def look(self, b: Box) -> int32: ...


class Lk:
    @readonly
    def look(self, b: Box) -> int32:
        return b.n


@readonly
def via(lk: Looker, b: Box) -> int32:
    return lk.look(b)  # tpyc: ok


# Two @dynamic parents declare one slot in each spelling; one class fills it.
@dynamic
class PeekRo(Protocol):
    @readonly
    def peek(self, b: Box) -> int32: ...


@dynamic
class PeekEx(Protocol):
    @readonly
    def peek(self, b: readonly[Box]) -> int32: ...


class Both(PeekRo, PeekEx):
    @readonly
    def peek(self, b: Box) -> int32:  # tpyc: ok
        return b.n * 2


def peek_ro(p: PeekRo, b: Box) -> int32:
    return p.peek(b)


def peek_ex(p: PeekEx, b: Box) -> int32:
    return p.peek(b)


# Structural inference: T of a `readonly[T]` requirement binds from a
# `@readonly` member's bare parameter.
class Reader[T](Protocol):
    def read(self, b: readonly[T]) -> int32: ...


class BoxReader:
    @readonly
    def read(self, b: Box) -> int32:
        return b.n + 100


def read_with[T](r: Reader[T], b: readonly[T]) -> int32:
    return r.read(b)


# T bound from the conformer alone.
def reader_arity[T](r: Reader[T]) -> int32:
    return 1


# Protocol-to-protocol inference: a `readonly[T]` requirement binds T of a
# `@readonly` one.
class Source[T](Protocol):
    @readonly
    def get(self, x: readonly[T]) -> int32: ...


class Target[T](Protocol):
    @readonly
    def get(self, x: T) -> int32: ...


class Getter:
    @readonly
    def get(self, x: Box) -> int32:
        return x.n + 1000


def use_target[T](s: Target[T], x: T) -> int32:
    return s.get(x)


def via_source(s: Source[Box], x: Box) -> int32:
    return use_target(s, x)  # tpyc: ok


# A receiver-only member whose parameter is spelled readonly under a Send
# bound meets a `@readonly` requirement.
class Sends[T](Protocol):
    @readonly
    def send(self, x: Send[T]) -> int32: ...


class Sender[T](Sends[T]):
    def send(self: readonly[Self], x: Send[readonly[T]]) -> int32:  # tpyc: ok
        return 7


def send_via(s: Sends[int32]) -> int32:
    return s.send(3)


# The same member at a class argument: `Send[readonly[Box]]` meets the
# requirement's `Send[Box]`.
def send_box_via(s: Sends[Box], b: Box) -> int32:
    return s.send(b)  # tpyc: ok


# A readonly requirement is met by a readonly member parameter, never by an
# `Own[...]` one (error_readonly_own_member_borrow_requirement); an
# `Own[...]` member meets an `Own[...]` requirement, `@readonly` or not.
class Keeps(Protocol):
    @readonly
    def keep(self, b: Own[Box]) -> int32: ...


class Views(Protocol):
    def view(self, b: readonly[Box]) -> int32: ...


class Holder:
    @readonly
    def keep(self, b: Own[Box]) -> int32:
        return b.n + 1

    @readonly
    def view(self, b: Box) -> int32:
        return b.n + 2


# An `Own[int32]` member parameter is the plain by-value `int32`: it meets
# a `@readonly` requirement's `int32`.
class SeesInt(Protocol):
    @readonly
    def see(self, x: int32) -> int32: ...


class IntOwner:
    @readonly
    def see(self, x: Own[int32]) -> int32:
        return x + 1


def see_via(s: SeesInt) -> int32:
    return s.see(41)  # tpyc: ok


def keep_via(k: Keeps, n: int32) -> int32:
    return k.keep(Box(n))


def view_via(v: Views, b: Box) -> int32:
    return v.view(b)


def main() -> None:
    b = Box(1)
    alias = b
    print("req: readonly caller", via(Lk(), b))
    # Written through another reference after the call: the next read sees it.
    alias.n = 2
    print("req: readonly caller after write", via(Lk(), b))
    print("req: slot", peek_ro(Both(), b), peek_ex(Both(), b))
    print("req: inference", read_with(BoxReader(), b), reader_arity(BoxReader()))
    print("req: p2p", via_source(Getter(), b))
    alias.n = 3
    print("req: p2p after write", via_source(Getter(), b))
    print("req: send", send_via(Sender[int32]()))
    print("req: send box", send_box_via(Sender[Box](), b))
    print("req: own scalar", see_via(IntOwner()))
    print("req: own", keep_via(Holder(), 5), view_via(Holder(), b))
