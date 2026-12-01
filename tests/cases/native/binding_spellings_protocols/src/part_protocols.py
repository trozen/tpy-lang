# What a binding writes through a protocol parameter, beside the TPy twin
# with the same signature: a narrowed union argument is asked at its
# declared union, in the scope of the call, also when the check waits for
# Phase 2; `Self` in a member's result is the protocol at any depth; a
# `@dynamic` protocol is answered conservatively (written); a narrowed
# Optional's protocol arm resolves no member of its own (written, warned at
# a live iterator), a generic protocol slot runs a list's own `__iter__`
# (read) and a generator expression's frame (written). The Optional
# and union slots' binding legs are unpinned: their calls stop at
# BUGS.md#binding-nested-protocol-arg-rejects. The borrowed-container
# warning does not ask the argument's members yet: it reads the callee's
# signature and facts, so a protocol slot not spelled `readonly[...]` is
# warned for the binding and the twin alike (TODO.md "one write record per
# executed call").
__tpy__ = {"includes": ["native_types.hpp"]}
from typing import Iterable, Iterator, Protocol, Self
from tpy import Own, dynamic, int32, readonly
from tpy.extern import native


class Peeks(Protocol):
    def peek(self) -> int32: ...


class PeekRows(list[int32]):
    def peek(self) -> int32:
        return len(self)


class GrowRows(list[int32]):
    def peek(self) -> int32:
        self.append(99)
        return len(self)


@native("peek_twice")
def bind_peek(p: Peeks) -> int32: ...


def twin_peek(p: Peeks) -> int32:
    return p.peek() * 2


def narrowed_bind(xs: PeekRows | GrowRows) -> int32:
    if isinstance(xs, PeekRows):
        it = iter(xs)
        # asked at the declared union: `GrowRows.peek` may grow `xs`
        v = bind_peek(xs)  # tpyc: warning(/Passing borrowed container 'xs'/)
        return v + next(it, 0)
    return 0


def narrowed_twin(xs: PeekRows | GrowRows) -> int32:
    if isinstance(xs, PeekRows):
        it = iter(xs)
        # right, as for the binding: the twin is instantiated at the
        # declared union, whose `GrowRows.peek` may grow `xs` under `it`
        v = twin_peek(xs)  # tpyc: warning(/Passing borrowed container 'xs'/)
        return v + next(it, 0)
    return 0


def narrowed_opt_bind(xs: PeekRows | None) -> int32:
    if xs is not None:
        it = iter(xs)
        # the borrowed-container warning reads the binding's signature: a
        # protocol slot not spelled `readonly[...]` is written
        # (BUGS.md#borrow-warning-binding-reads-signature)
        v = bind_peek(xs)  # tpyc: warning(/Passing borrowed container 'xs'/)
        return v + next(it, 0)
    return 0


def plain_bind(xs: PeekRows) -> int32:
    it = iter(xs)
    # read off the binding's signature, not `PeekRows.peek`: warned
    # (BUGS.md#borrow-warning-binding-reads-signature)
    v = bind_peek(xs)  # tpyc: warning(/Passing borrowed container 'xs'/)
    return v + next(it, 0)


def plain_twin(xs: PeekRows) -> int32:
    it = iter(xs)
    # the twin writes `p` through its protocol: warned, as the binding is
    v = twin_peek(xs)  # tpyc: warning(/Passing borrowed container 'xs'/)
    return v + next(it, 0)


class Fresh(Protocol):
    @readonly
    def fresh(self) -> Own[Self]: ...


class Maybe(Protocol):
    @readonly
    def maybe(self) -> Self | None: ...


class Item:
    v: int32

    def __init__(self, v: int32) -> None:
        self.v = v

    @readonly
    def fresh(self) -> Own[Item]:
        return Item(self.v)

    @readonly
    def maybe(self) -> Item | None:
        return None


@native("own_size")
def bind_fresh(p: Fresh) -> int32: ...


def twin_fresh(p: Fresh) -> int32:
    p.fresh()
    return 1


@native("opt_size")
def bind_maybe(p: Maybe) -> int32: ...


def fresh_bind(r: Item) -> int32:
    # a top-level `Self` result: `r` stays const
    return bind_fresh(r)  # tpyc: ok


def fresh_twin(r: Item) -> int32:
    return twin_fresh(r)


def maybe_bind(r: Item) -> int32:
    # `Self` inside `Self | None` is the protocol too: `r` stays const (the
    # twin's `p.maybe()` through the protocol fails the C++ build today,
    # BUGS.md#protocol-self-optional-result-concept)
    return bind_maybe(r)  # tpyc: ok


@dynamic
class DynPeeks(Protocol):
    @readonly
    def peek(self) -> int32: ...


class RoPeeks(Protocol):
    @readonly
    def peek(self) -> int32: ...


class RoSize(Protocol):
    @readonly
    def size(self) -> int32: ...


class Cup:
    v: int32

    def __init__(self, v: int32) -> None:
        self.v = v

    @readonly
    def peek(self) -> int32:
        return self.v


@native("dyn_peek")
def bind_dyn(p: DynPeeks) -> int32: ...


def twin_dyn(p: DynPeeks) -> int32:
    return p.peek()


# An argument at a binding's Optional or union protocol slot is refused at
# the call today (BUGS.md#binding-nested-protocol-arg-rejects), so only the
# twins run.
def twin_opt(p: RoPeeks | None) -> int32:
    return 0


def twin_either(p: RoPeeks | RoSize) -> int32:
    return 0


def dyn_bind(p: DynPeeks) -> int32:
    # no twin answers a `@dynamic` protocol's members at the call: the
    # binding is taken to write `p`, which stays mutable
    return bind_dyn(p)  # tpyc: ok


def dyn_twin(p: DynPeeks) -> int32:
    return twin_dyn(p)


def opt_twin(c: Cup) -> int32:
    # the twin's body facts count it written as well: `c` is mutable
    return twin_opt(c)


def either_twin(c: Cup) -> int32:
    # the twin's body reads nothing: `c` is const
    return twin_either(c)


class Step[T](Protocol):
    def step(self) -> T: ...
    def __iter__(self) -> Iterator[T]: ...


@native("step_once")
def bind_step(p: Step[int32]) -> int32: ...


def twin_step(p: Step[int32]) -> int32:
    return p.step()


def opt_arm_bind(p: Step[int32] | None) -> int32:
    if p is not None:
        it = iter(p)
        # the protocol arm has no members of its own: `p` may be written
        n = bind_step(p)  # tpyc: warning(/Passing borrowed container 'p'/)
        del it
        return n
    return 0


def opt_arm_twin(p: Step[int32] | None) -> int32:
    if p is not None:
        it = iter(p)
        # its TPy twin: the same
        n = twin_step(p)  # tpyc: warning(/Passing borrowed container 'p'/)
        del it
        return n
    return 0


@native("sum_iterable")
def sum_iterable(it: Iterable[int32]) -> int32: ...


class Counter:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n

    def bump(self) -> int32:
        self.n += 1
        return self.n


def list_arg(xs: list[int32]) -> int32:
    it = iter(xs)
    # read off the binding's signature, not `list.__iter__`: warned
    # (BUGS.md#borrow-warning-binding-reads-signature)
    n = sum_iterable(xs)  # tpyc: warning(/Passing borrowed container 'xs'/)
    return n + next(it, 0)


def genexpr_arg(cs: list[Counter]) -> int32:
    # the generator expression's frame runs `bump`: `cs` binds mutable
    return sum_iterable(c.bump() for c in cs)  # tpyc: ok


def main() -> None:
    ys = [1, 2]
    print("protocols: list arg", list_arg(ys))
    ys.append(3)
    print("protocols: list arg after", len(ys))
    cs = [Counter(1), Counter(2)]
    print("protocols: genexpr", genexpr_arg(cs), cs[0].n)
    cs[0].n = 7
    print("protocols: genexpr after", cs[0].n)
    xs = PeekRows()
    xs.append(10)
    print("protocols: narrowed", narrowed_bind(xs), narrowed_twin(xs))
    print("protocols: plain", plain_bind(xs), plain_twin(xs))
    print("protocols: narrowed opt", narrowed_opt_bind(xs))
    xs.append(11)
    print("protocols: rows after", len(xs))
    r = Item(4)
    print("protocols: fresh", fresh_bind(r), fresh_twin(r))
    print("protocols: maybe", maybe_bind(r))
    r.v = 5
    print("protocols: item after", r.v, fresh_twin(r))
    c = Cup(3)
    print("protocols: dyn", dyn_bind(c), dyn_twin(c))
    print("protocols: opt", opt_twin(c))
    print("protocols: either", either_twin(c))
    c.v = 6
    print("protocols: cup after", c.v, dyn_twin(c))
