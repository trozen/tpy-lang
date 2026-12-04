# A filled annotation is resolved as written, each `_` replaced by the type
# its value gives: the construction rules warn and canonicalize as for the
# spelled twin, printed beside it. The module binds `_` to a value (a
# `Final` read), which leaves `_` a hole.
from __future__ import annotations

from typing import Callable, ClassVar, Final, Optional

from tpy import Array, Own, Ptr, Send, int32, readonly
from part_aliases import First, Pair, Tree

K: Final = 2
_: Final = K

# A Send marker over a Send type erases, as `Send[int32]` does.
G: Send[_] = 7  # tpyc: type(int32)
F_S: Final[Send[_]] = 8  # tpyc: type(int32)


class T:
    pass


class Limits:
    C: ClassVar[Send[_]] = 3
    D: Final[Send[_]] = 4
    n: Send[_] = 42
    # An alias that drops the `_` leaves a default the hole would take.
    m: First[int32, _] = -6  # tpyc: ok

    def __init__(self) -> None:
        pass


# The enclosing type parameter `T`, not the module's class `T`. Both warn
# alike: storing `x` in the list copies a `T` that is not a value type.
def count_of[T](x: T) -> int32:
    d: dict[_, list[T]] = {1: [x]}  # tpyc: type(/dict\[int32, list\[T\]\]/) warning(/may copy T/)
    d_t: dict[int32, list[T]] = {1: [x]}  # tpyc: warning(/may copy T/)
    return len(d[1]) + len(d_t[1])


def nullable(p: Ptr[int32]) -> None:
    # The redundant `| None` over a pointer warns once, as spelled.
    a: Optional[_] = p  # tpyc: warning(/`Optional\[Ptr\[int32\]\]` is redundant/)
    b: _ | None = p  # tpyc: warning(/`Ptr\[int32\] \| None` is redundant/)
    # An alias that drops the `_` keeps the warning of the part it keeps.
    c: First[Optional[Ptr[int32]], _] = p  # tpyc: warning(/`Optional\[Ptr\[int32\]\]` is redundant/)
    c_t: First[Optional[Ptr[int32]], int32] = p  # tpyc: warning(/`Optional\[Ptr\[int32\]\]` is redundant/)
    print("nullable:", a is None, b is None, c is None, c_t is None)


def five(a: Ptr[int32], b: Ptr[int32]) -> int32:
    return 5


def two_sites() -> None:
    # Each redundant part warns at its own line, as in the spelled twin.
    f: Callable[[
        Optional[Ptr[int32]],  # tpyc: warning(/`Optional\[Ptr\[int32\]\]` is redundant/)
        Optional[Ptr[int32]],  # tpyc: warning(/`Optional\[Ptr\[int32\]\]` is redundant/)
    ], _] = five
    print("two sites:", f(None, None))


# A `_` at a class's integer parameter takes the value's length, and one at
# an `Array` length the enclosing body's own `N`, as `Buf[3]` and
# `Array[int32, N]` are spelled.
class Buf[N: int]:
    n: int32

    def __init__(self) -> None:
        self.n = 0

    def fill(self, a: Array[int32, N]) -> int:
        b: Array[int32, _] = a  # tpyc: type(/Array\[int32, N\]/)
        b[0] = 9
        b_t: Array[int32, N] = a
        return len(b) + len(b_t)


# A `_` at a class's integer parameter from a value whose length is the
# enclosing `M`: `inferred` is the caller's object, so the write shows
# through `b`.
class Reader[M: int]:
    def run(self, b: Buf[M]) -> int32:
        inferred: Buf[_] = b  # tpyc: type(/Buf\[M\]/)
        inferred.n = 17
        return b.n


# A call of a generic method infers the method's own `V`; the `N` in its
# parameter types is the enclosing class's, not the method's. The writes
# through `xs` and `r` reach the caller's objects.
class Applier[N: int]:
    def apply[V](self, xs: Array[int32, N], value: V) -> V:
        xs[0] = 5
        return value

    def apply_row[V](self, r: Buf[N], value: V) -> V:
        r.n = 6
        return value

    def outer(self, xs: Array[int32, N], r: Buf[N]) -> int32:
        return self.apply(xs, 82) + self.apply_row(r, 1)  # tpyc: ok


# A `None` at a parameter spelled `T | None` in the enclosing class's `T`
# fills its None arm and binds nothing: the method's own `V` comes from
# `value`, also under `Own` / `readonly`. A `V | None` the method solves
# still takes `V` from the rest.
class Holder[T]:
    nones: int32

    def __init__(self) -> None:
        self.nones = 0

    def apply[V](self, x: T | None, value: V) -> V:
        if x is None:
            self.nones += 1
        return value

    def pick[V](self, x: V | None, value: V) -> V:
        return value

    # Right to warn: the body drops the `None` it was handed to own.
    def apply_own[V](self, x: Own[T | None], value: V) -> V:  # tpyc: warning(/never consumed/)
        return value

    def apply_ro[V](self, x: readonly[T | None], value: V) -> V:
        return value

    def run(self) -> int32:
        return self.apply(None, 7) + self.pick(None, 1)  # tpyc: ok

    def run_wrapped(self) -> int32:
        return self.apply_own(None, 7) + self.apply_ro(None, 20)  # tpyc: ok


# A `None` alone at the callee's own `V | None` still binds `V`.
def none_only[V](x: V | None) -> int32:
    return 2


# A `None` at the callee's own `V | None` under `readonly` / `Own` fills
# its None arm and leaves `V` to `y`, as without the wrapper; so does one
# at an Optional whose payload names no type parameter (`list[int32]`).
def ro_none[V](x: readonly[V | None], y: V) -> V:
    return y


def list_none[V](x: list[int32] | None, v: V) -> V:
    return v


# A `None` at a nested Optional binds the parameter only it names, as at
# `V | None`.
def nested_none[V](x: Optional[Optional[V]]) -> int32:
    return 17


# A rigid payload inside a container: `list[T] | None` names only the
# class's `T`, so the `None` binds nothing and `v` gives `V`. The solvable
# twin (a free `list[V] | None` with `f(None, 2)`) is refused as on the
# base (BUGS.md#none-at-optional-solvable-payload-no-infer).
class ListReader[T]:
    def apply[V](self, x: list[T] | None, v: V) -> V:
        return v

    def run(self) -> int32:
        return self.apply(None, 42)  # tpyc: ok


class Wrapped:
    def ro[V](self, x: readonly[V | None], y: V) -> V:
        return y

    # Right to warn: the body drops the `None` it was handed to own.
    def own[V](self, x: Own[V | None], y: V) -> V:  # tpyc: warning(/never consumed/)
        return y


def int_params() -> None:
    x: Buf[_] = Buf[3]()  # tpyc: type(/Buf\[3\]/)
    x_t: Buf[3] = Buf[3]()
    a = Array[int32, 3]()
    print("int params:", x.fill(a), x_t.fill(a), a[0])
    print("int param from M:", Reader[3]().run(Buf[3]()))
    arr = Array[int32, 3]()
    row = Buf[3]()
    print("generic method in N:", Applier[3]().outer(arr, row), arr[0], row.n)
    h = Holder[str]()
    print("generic method rigid optional:", h.run(), h.nones, none_only(None))
    print("generic method rigid wrapped optional:", h.run_wrapped())
    w = Wrapped()
    print("none arm wrapped:", ro_none(None, 7), w.ro(None, 8), w.own(None, 9))  # tpyc: ok
    print("none arm list:", list_none(None, 1))  # tpyc: ok
    print("none arm nested:", nested_none(None))  # tpyc: ok
    print("none arm rigid list:", ListReader[int32]().run())


def main() -> None:
    print("underscore final:", _)
    lim = Limits()
    print("send:", G, F_S, Limits.C, Limits.D, lim.n, lim.m)
    print("type param:", count_of(5))
    # The length a construction gives fills the INT slot.
    arr: Array[int32, _] = Array[int32, 3]()  # tpyc: type(/Array\[int32, 3\]/)
    arr_t: Array[int32, 3] = Array[int32, 3]()
    print("array:", len(arr), len(arr_t))
    nullable(None)
    # Aliases from another module are expanded as in the spelled twin.
    p: Pair = (1, 2)
    a: tuple[_, Pair] = (1, p)  # tpyc: type(/tuple\[int32, tuple\[int32, int32\]\]/)
    a_t: tuple[int32, Pair] = (1, p)
    t: Tree[int32] = 2
    b: tuple[_, Tree[int32]] = (3, t)  # tpyc: ok
    t2: Tree[int32] = 2
    b_t: tuple[int32, Tree[int32]] = (3, t2)
    print("aliases:", a[1][1], a_t[1][1], b[0], b_t[0])
    # An alias that drops an argument drops its `_` too.
    c: First[_, _] = 4  # tpyc: type(int32)
    c_t: First[int32, int32] = 4
    print("dropped:", c, c_t)
    two_sites()
    int_params()
