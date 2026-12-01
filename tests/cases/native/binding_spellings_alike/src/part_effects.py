# A binding runs code: a decided test keeps an undecorated operator
# binding's call, a `@pure` one too, which may raise, as its TPy twin's; a
# builtin's operator (a `str` compare) is dropped, and so, unlike its twin,
# is a template operator dunder. A native `__next__`
# signals the end itself (no missing-StopIteration warning); an undecorated
# `@dispatch` variant of a native class is a binding, as a decorated one is.
# What a binding writes through a protocol parameter is read off the
# protocol's members along its MRO (an inherited field too) and, at the
# call, the argument's own members (`writes()` below); the
# borrowed-container warning reads the signature instead.
__tpy__ = {"includes": ["native_types.hpp"]}
from typing import Iterable, Iterator, Protocol
from tpy import dispatch, int32, pure, uint8
from tpy.extern import native, cpp_template
from tplib.box import Box
from part_lent import Cell


@native
class P:
    v: int32

    def __eq__(self, other: P) -> bool: ...

    @cpp_template("{self}.same({0})")
    def same(self, other: P) -> bool: ...

    @cpp_template("{self}.lt({0})")
    def __lt__(self, other: P) -> bool: ...


@native
def calls() -> int32: ...


# Declared only: no warning that `__next__` never raises StopIteration.
@native
class Countdown:
    n: int32

    def __iter__(self) -> Countdown: ...

    def __next__(self) -> int32: ...  # tpyc: ok


@native
class Holder:
    def __init__(self) -> None: ...

    def count(self) -> int32: ...

    @native("count")
    def count_bare(self) -> int32: ...


@native
class Pick:
    def __init__(self) -> None: ...

    @dispatch
    def pick(self, v: int32) -> int32: ...

    @dispatch
    def pick(self, s: str) -> int32: ...


class Strict:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n

    @pure
    def __eq__(self, other: "Strict") -> bool:
        if self.n == other.n:
            raise ValueError("equal")
        return False


@native
class PureStrict:
    n: int32

    @pure
    def __eq__(self, other: PureStrict) -> bool: ...


def pure_binding_fold() -> None:
    a = PureStrict(1)
    b = PureStrict(1)
    try:
        # a `@pure` binding dunder runs in a decided test as its twin does
        if (a == b) and False:  # tpyc: ok
            print("effects: never")
        print("effects: pure binding returned")
    except ValueError:
        print("effects: pure binding raised")
    try:
        # a `match` subject calling the binding dunder runs it as well
        match a == b:  # tpyc: ok
            case True:
                print("effects: match true")
            case _:
                print("effects: match other")
    except ValueError:
        print("effects: match raised")
    s = "a"
    # a builtin str comparison runs no user code: the test folds away
    if (s == "b") and False:  # tpyc: ok
        print("effects: never")


def pure_body_fold() -> None:
    a = Strict(1)
    b = Strict(1)
    try:
        # a bodied `@pure` dunder still runs in a decided test: it raises
        if (a == b) and False:  # tpyc: ok
            print("effects: never")
        print("effects: pure body returned")
    except ValueError:
        print("effects: pure body raised")
    a.n = 2
    print("effects: pure body after", a == b)


def main() -> None:
    pure_body_fold()
    pure_binding_fold()
    p = P(1)
    q = P(1)
    # the operator binding runs though the test is decided
    if (p == q) and False:  # tpyc: ok
        print("effects: never")
    # the template binding runs too
    if p.same(q) and False:  # tpyc: ok
        print("effects: never")
    # a template operator dunder is folded away where its TPy twin runs
    # (BUGS.md#template-operator-dunder-decided-test-folded)
    if (p < q) and False:  # tpyc: ok
        print("effects: never")
    print("effects: eq calls", calls())
    # undecorated / bare @native through a `__deref__` wrapper; a record
    # result through one is refused for a binding where its TPy twin
    # compiles (BUGS.md#deref-member-binding-two-arms)
    bx = Box(Holder())
    print("effects: deref", bx.count(), bx.count_bare())  # tpyc: ok
    k = Pick()
    print("effects: dispatch", k.pick(4), k.pick("abc"))
    writes()


class Valued(Protocol):
    value: int32


class DerivedValued(Valued, Protocol):
    pass


class Slot:
    value: int32

    def __init__(self, value: int32) -> None:
        self.value = value


class Walk[T](Protocol):
    def __iter__(self) -> Walk[T]: ...

    def __next__(self) -> T: ...


@cpp_template("({0}.value = 9)")
def poke_derived(x: DerivedValued) -> None: ...


@native
def change_walk(it: Walk[Cell]) -> None: ...


@native
@pure
def f_sum(it: Iterator[int32]) -> int32: ...


@native
def ext_bind(ys: list[int32], xs: Iterable[int32]) -> None: ...


def inherited_field(s: Slot) -> None:
    # the field the protocol inherits is written: `s` stays mutable
    poke_derived(s)  # tpyc: ok


def walk(xs: list[Cell]) -> None:
    # a custom iterator protocol over writable cells: `xs` stays mutable
    it = iter(xs)
    change_walk(it)  # tpyc: ok


def summed(it: Iterator[int32]) -> int32:
    # `@pure` speaks for the binding; the iterator's own `__next__` still
    # advances `it`, a forwarding parameter
    return f_sum(it)  # tpyc: ok


def fwd_list(it: Iterator[int32], ys: list[int32]) -> None:
    # list.extend advances the caller's iterator: forwarded as written
    ys.extend(it)  # tpyc: ok


def lst(xs: list[int32], ys: list[int32]) -> None:
    # a list's iteration writes nothing: `xs` is const
    ys.extend(xs)  # tpyc: ok


def fwd_ba(it: Iterator[uint8], b: bytearray) -> None:
    # bytearray.extend advances the caller's iterator: forwarded as written
    b.extend(it)  # tpyc: ok


class Countdown:
    left: int32

    def __init__(self) -> None:
        self.left = 2

    def __iter__(self) -> "Countdown":
        return self

    def __next__(self) -> int32:
        if self.left > 0:
            self.left -= 1
            return self.left
        raise StopIteration


def fwd_counter_ext(c: Countdown, ys: list[int32]) -> None:
    # a self-iterating record is advanced: `c` stays mutable
    ys.extend(c)  # tpyc: ok


def lst_ba(xs: list[int32], b: bytearray) -> None:
    b.extend(xs)  # tpyc: ok


def writes() -> None:
    s = Slot(1)
    inherited_field(s)
    xs = [Cell(1)]
    walk(xs)
    print("writes:", s.value, xs[0].v)
    # annotated: the literal's element type is not resolved through the
    # protocol parameter (BUGS.md#pending-literal-protocol-twin-unresolved)
    ns: list[int32] = [1, 2]
    print("writes: pure", summed(iter(ns)))
    ys: list[int32] = []
    it = iter(ns)
    fwd_list(it, ys)
    lst(ns, ys)
    print("writes: extend", len(ys), next(it, -1))
    us: list[uint8] = [65, 66]
    b = bytearray()
    it3 = iter(us)
    fwd_ba(it3, b)
    c = Countdown()
    fwd_counter_ext(c, ys)
    # bytearray.extend only reads `ns`: no borrowed-container warning here,
    # where master warns (BUGS.md#frame-check-twin-refused-binding-accepted)
    lst_ba(ns, b)  # tpyc: ok
    print("writes: forwarded", len(b), next(it3, 0), c.left, len(ys))
    # `it2` borrows `ns`: the borrowed-container warning reads the
    # bindings' signatures, which may write an `Iterable` argument
    # (BUGS.md#borrow-warning-binding-reads-signature)
    it2 = iter(ns)
    ext_bind(ys, ns)  # tpyc: warning(/Passing borrowed container 'ns' to non-readonly parameter 'xs'/)
    ys.extend(ns)  # tpyc: warning(/Passing borrowed container 'ns' to non-readonly parameter 'iterable'/)
    print("writes: borrowed", len(ys), next(it2, -1))
