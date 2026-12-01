# A `@dynamic` protocol slot: no twin answers its members at the call, so a
# `@readonly` / `@pure` binding is answered by its declaration, as its
# `@readonly` TPy twin is by its body -- the callers stay const and may
# keep a frame open across loop passes. An undecorated binding stays
# written, so its caller stays mutable.
__tpy__ = {"includes": ["native_types.hpp"]}
from typing import Iterator, Protocol
from tpy import dynamic, int32, pure, readonly
from tpy.extern import native


@dynamic
class DynCounts(Protocol):
    @readonly
    def peek(self) -> int32: ...


class CountRows(list[int32]):
    @readonly
    def peek(self) -> int32:
        return len(self)


@native("dyn_peek_mut")
def bind_dyn(p: DynCounts) -> int32: ...


@readonly
@native("dyn_peek_ro")
def ro_bind_dyn(p: DynCounts) -> int32: ...


@pure
@native("dyn_peek_pure")
def pure_bind_dyn(p: DynCounts) -> int32: ...


@readonly
def ro_twin_dyn(p: DynCounts) -> int32:
    return p.peek()


def wrap_bind(p: DynCounts) -> int32:
    # undecorated: the binding is taken to write `p`, which stays mutable
    return bind_dyn(p)  # tpyc: ok


def wrap_ro_bind(p: DynCounts) -> int32:
    # declared to write nothing: `p` is const, as in `wrap_ro_twin`
    return ro_bind_dyn(p)  # tpyc: ok


def wrap_pure_bind(p: DynCounts) -> int32:
    # `@pure` answers the same: `p` is const
    return pure_bind_dyn(p)  # tpyc: ok


def wrap_ro_twin(p: DynCounts) -> int32:
    return ro_twin_dyn(p)


def items(xs: CountRows) -> Iterator[int32]:
    for x in xs:
        yield x


def loop_ro_bind(xs: CountRows) -> Iterator[int32]:
    for i in range(2):
        g = items(xs)
        yield next(g, 0)
        # the binding writes nothing: `g` may stay open across passes
        yield wrap_ro_bind(xs)  # tpyc: ok


def loop_ro_twin(xs: CountRows) -> Iterator[int32]:
    for i in range(2):
        g = items(xs)
        yield next(g, 0)
        yield wrap_ro_twin(xs)


def main() -> None:
    xs = CountRows()
    xs.append(5)
    print("dyn slot: undecorated", wrap_bind(xs))
    print("dyn slot:", wrap_ro_bind(xs), wrap_pure_bind(xs), wrap_ro_twin(xs))
    print("dyn slot: loop bind", list(loop_ro_bind(xs)))
    print("dyn slot: loop twin", list(loop_ro_twin(xs)))
    # the callers saw `xs` itself: a later append shows through each
    xs.append(6)
    print("dyn slot: after", wrap_ro_bind(xs), wrap_pure_bind(xs), wrap_ro_twin(xs))
