# Special-method signatures and `@overload` stubs: a parameter spelled
# `readonly[...]` is checked by its core, as the bare or `@readonly` twin.
from typing import Any, Literal, Protocol, Self, overload
from tpy import readonly, int32, int64, nocopy, ValueType


# __getattr__ / __setattr__ / __delattr__: the name parameter is a `str`
# either way.
class DynEx:
    @readonly
    def __getattr__(self, name: readonly[str]) -> Any:  # tpyc: ok
        return len(name)

    def __setattr__(self, name: readonly[str], value: int) -> None:  # tpyc: ok
        print("dyn ex set", name, value)

    def __delattr__(self, name: readonly[str]) -> None:  # tpyc: ok
        print("dyn ex del", name)


class DynBare:
    @readonly
    def __getattr__(self, name: str) -> Any:
        return len(name)

    def __setattr__(self, name: str, value: int) -> None:
        print("dyn bare set", name, value)

    def __delattr__(self, name: str) -> None:
        print("dyn bare del", name)


def dyn_attrs() -> None:
    e = DynEx()
    print("dyn ex get", e.abc)
    e.k = 3
    del e.k
    b = DynBare()
    print("dyn bare get", b.abc)
    b.k = 3
    del b.k


# __exit__: `exc_val: readonly[BaseException | None]` inspects the
# exception as `exc_val: BaseException | None` does.
@nocopy
class ExitEx:
    exits: int32

    def __init__(self) -> None:
        self.exits = 0

    def __enter__(self) -> "ExitEx":
        return self

    def __exit__(self, exc_type: None,
                 exc_val: readonly[BaseException | None],  # tpyc: ok
                 exc_tb: None) -> bool:
        self.exits += 1
        print("exit ex", exc_val is not None, str(exc_val) if exc_val is not None else "-")
        return True


@nocopy
class ExitBare:
    exits: int32

    def __init__(self) -> None:
        self.exits = 0

    def __enter__(self) -> "ExitBare":
        return self

    def __exit__(self, exc_type: None, exc_val: BaseException | None,
                 exc_tb: None) -> bool:
        self.exits += 1
        print("exit bare", exc_val is not None, str(exc_val) if exc_val is not None else "-")
        return True


def exits() -> None:
    ex = ExitEx()
    with ex:
        raise ValueError("boom")
    with ex:
        pass
    print("exit ex count", ex.exits)
    bare = ExitBare()
    with bare:
        raise ValueError("boom")
    with bare:
        pass
    print("exit bare count", bare.exits)


@nocopy
class P:
    def __init__(self, n: int32) -> None:
        self.n = n


# A `readonly[int32]` stub is a member of the implementation's union,
# and a `readonly[P]` stub covers the payload of `P | None`.
class Stepper:
    def __init__(self, n: int32) -> None:
        self.n = n

    @overload
    def step(self, x: readonly[int32]) -> int32: ...  # tpyc: ok
    @overload
    def step(self, x: str) -> int32: ...
    def step(self, x: int32 | str) -> int32:
        if isinstance(x, str):
            return len(x)
        return x + self.n


@overload
def peek(p: readonly[P]) -> int32: ...  # tpyc: ok
@overload
def peek(p: None) -> int32: ...
def peek(p: P | None) -> int32:
    return -1 if p is None else p.n


def unions() -> None:
    s = Stepper(1)
    print("union step", s.step(2), s.step("abc"))
    p = P(4)
    print("union peek", peek(p), peek(None))
    p.n = 5  # the stub borrowed `p`: the change shows through it
    print("union peek after", peek(p))


# A stub's `readonly[X]` matches an implementation's `X`, as a
# `@readonly` stub does; the copy takes the stub's declaration.
class HasArea(Protocol):
    @readonly
    def area(self) -> int32: ...


@nocopy
class Sq:
    def __init__(self, s: int32) -> None:
        self.s = s

    @readonly
    def area(self) -> int32:
        return self.s * self.s


@overload
def area_ex(x: readonly[HasArea]) -> int32: ...  # tpyc: ok
@overload
def area_ex(x: readonly[HasArea], n: int32) -> int32: ...
def area_ex(x: HasArea, n: int32 = 0) -> int32:
    return x.area() + n


@overload
@readonly
def area_ro(x: HasArea) -> int32: ...
@overload
@readonly
def area_ro(x: HasArea, n: int32) -> int32: ...
def area_ro(x: HasArea, n: int32 = 0) -> int32:
    return x.area() + n


# The reverse: a `readonly[P]` / `@readonly` implementation needs readonly
# stubs (a plain one is refused), either spelling over either: the copies
# take `const P&`.
@overload
def total_ex(p: readonly[P]) -> int32: ...  # tpyc: ok
@overload
@readonly
def total_ex(p: P, k: int32) -> int32: ...
def total_ex(p: readonly[P], k: int32 = 0) -> int32:
    return p.n + k


@overload
@readonly
def total_ro(p: P) -> int32: ...
@overload
def total_ro(p: readonly[P], k: int32) -> int32: ...
@readonly
def total_ro(p: P, k: int32 = 0) -> int32:
    return p.n + k


# A `Literal` stub's parameter holds the implementation's core type: the
# copies below take a BigInt (`int`) and an `int64`, never the literal's
# default `int32`, whichever spelling declares the implementation readonly.
@overload
def power_ex(x: Literal[2]) -> int: ...
@overload
def power_ex(x: int) -> int: ...
def power_ex(x: readonly[int]) -> int:
    return x ** 70  # tpyc: ok


@overload
def power_ro(x: Literal[2]) -> int: ...
@overload
def power_ro(x: int) -> int: ...
@readonly
def power_ro(x: int) -> int:
    return x ** 70


@overload
def wide_ex(x: Literal[2]) -> int: ...
@overload
def wide_ex(x: str) -> int: ...
def wide_ex(x: readonly[int64 | str]) -> int:
    if isinstance(x, str):
        return len(x)
    return x ** 40  # tpyc: ok


@overload
def wide_ro(x: Literal[2]) -> int: ...
@overload
def wide_ro(x: str) -> int: ...
@readonly
def wide_ro(x: int64 | str) -> int:
    if isinstance(x, str):
        return len(x)
    return x ** 40


# A readonly `Literal` stub, either spelling, is the literal's value over
# the implementation's `int`: a BigInt, not an `int32`.
@overload
def power_lex(x: readonly[Literal[2]]) -> int: ...
@overload
def power_lex(x: int) -> int: ...
def power_lex(x: int) -> int:
    return x ** 70  # tpyc: ok


@overload
@readonly
def power_lro(x: Literal[2]) -> int: ...
@overload
def power_lro(x: int) -> int: ...
def power_lro(x: int) -> int:
    return x ** 70


def literals() -> None:
    print("literal power", power_ex(2), power_ro(2), power_ex(3), power_ro(3))
    print("literal stub", power_lex(2), power_lro(2))
    print("literal wide", wide_ex(2), wide_ro(2), wide_ex("ab"), wide_ro("ab"))


# A receiver-only stub (`self: readonly[Self]`) over a `@readonly`
# implementation: the copy takes the stub's receiver declaration; the
# implementation's readonly `p` needs readonly stubs.
class Reader:
    @overload
    def read(self: readonly[Self], p: readonly[P]) -> int32: ...  # tpyc: ok
    @overload
    def read(self, p: readonly[P], k: int32) -> int32: ...
    @readonly
    def read(self, p: P, k: int32 = 0) -> int32:
        return p.n + k


# Plain stubs over a `@readonly` implementation's value-bounded `T`:
# readonly protects nothing in a value, so no stub needs it.
@overload
def vbound[T: ValueType](x: T) -> int32: ...  # tpyc: ok
@overload
def vbound[T: ValueType](x: T, k: int32) -> int32: ...
@readonly
def vbound[T: ValueType](x: T, k: int32 = 0) -> int32:
    return k


# A plain `None` stub over a `readonly[P] | None` implementation parameter:
# `None` holds nothing readonly protects.
@overload
def maybe(p: readonly[P]) -> int32: ...
@overload
def maybe(p: None) -> int32: ...  # tpyc: ok
def maybe(p: readonly[P] | None) -> int32:
    return -1 if p is None else p.n


def through_readonly(p: readonly[P]) -> int32:
    # A readonly argument reaches the `readonly[P]` stub's copy.
    return area_ex(Sq(p.n)) + peek(p)  # tpyc: ok


def stubs() -> None:
    sq = Sq(2)
    print("stub ex", area_ex(sq), area_ex(sq, 1))
    print("stub ro", area_ro(sq), area_ro(sq, 1))
    p = P(3)
    print("stub rev ex", total_ex(p), total_ex(p, 1))
    print("stub rev ro", total_ro(p), total_ro(p, 1))
    p.n = 4  # the copies borrowed `p`
    print("stub rev after", total_ex(p), total_ro(p))
    print("stub through", through_readonly(p))
    print("stub recv", Reader().read(p), Reader().read(p, 1))
    print("stub vbound", vbound(42), vbound(42, 3))
    print("stub maybe", maybe(p), maybe(None))


def main() -> None:
    dyn_attrs()
    exits()
    unions()
    stubs()
    literals()
