# A protocol slot is decided by the binding's declared parameter: a
# protocol of fields only has no member that writes, so a `@pure` /
# `@readonly` binding over it leaves the argument const (an undecorated
# one still writes its fields); a generic's `T` instantiated at a protocol
# type stays a type parameter, which `@pure` / `@readonly` answers.
__tpy__ = {"includes": ["native_types.hpp"]}
from typing import Iterator, Protocol
from tpy import ReferenceType, int32, pure, readonly
from tpy.extern import native


class HasN(Protocol):
    n: int32


# Fields only, but a marker ancestor's rule may run the type's dunders.
class HasNR(ReferenceType, Protocol):
    n: int32


class NBox(list[int32]):
    n: int32

    def __init__(self, n: int32) -> None:
        super().__init__()
        self.n = n


@pure
@native("read_n_p")
def read_n_pure(p: HasN) -> int32: ...


@readonly
@native("read_n_r")
def read_n_ro(p: HasN) -> int32: ...


@native("read_n_m")
def read_n_mut(p: HasN) -> int32: ...


@pure
@native("read_nr_p")
def read_nr_pure(p: HasNR) -> int32: ...


@pure
@readonly
@native("drain_count")
def drain[T](it: T) -> int32: ...


def total(b: NBox) -> int32:
    t = 0
    for x in b:
        # fields-only protocol, @pure and @readonly: no write reaches `b`
        t += x + read_n_pure(b) + read_n_ro(b)  # tpyc: ok
    return t


def items(b: NBox) -> Iterator[int32]:
    for x in b:
        yield x


def held(b: NBox) -> Iterator[int32]:
    for _ in range(2):
        g = items(b)
        yield next(g, 0)
        # `g` stays open across passes: the call writes nothing it borrows
        _ = read_n_pure(b)  # tpyc: ok


def written(b: NBox) -> int32:
    # undecorated: the binding may write the protocol's field, so `b` is
    # passed mutably
    return read_n_mut(b)  # tpyc: ok


def marker_written(b: NBox) -> int32:
    # a marker ancestor leaves the slot unresolved: `b` stays passed mutably
    # under `@pure` (BUGS.md#binding-marker-protocol-counts-written)
    return read_nr_pure(b)  # tpyc: ok


def gen() -> Iterator[int32]:
    yield 1
    yield 2


def drained() -> int32:
    g = gen()
    t = 0
    for x in g:
        # generic `T` at the generator's protocol type: no borrow warning
        t += x + drain(g)  # tpyc: ok
    return t


def main() -> None:
    b = NBox(5)
    b.append(1)
    print("declared slot: fields", total(b), list(held(b)), written(b))
    print("declared slot: marker", marker_written(b))
    print("declared slot: generic", drained())
