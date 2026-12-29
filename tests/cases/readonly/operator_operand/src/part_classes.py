# Operators on a readonly object, by kind of class: generic, inherited, not
# copyable, with an unmet type-parameter bound; and two readonly objects.
from __future__ import annotations
from typing import Protocol
from tpy import Own, dispatch, int32, nocopy, readonly
from fixtures import Vec


class Cup[T]:
    v: T

    def __init__(self, v: Own[T]) -> None:
        self.v = v

    def __add__(self, k: int32) -> int32:
        return k

    # The result type is the class's parameter.
    def __neg__(self) -> readonly[T]:
        return self.v


class Child(Vec):
    pass


@nocopy
class Token:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n

    def __add__(self, k: int32) -> int32:
        return self.n + k

    def __radd__(self, k: int32) -> int32:
        return k * 10 + self.n

    # Handed out by reference: a copy would not compile.
    def __pos__(self) -> readonly[Token]:
        return self


class Sized(Protocol):
    @readonly
    def size(self) -> int32: ...


class Gated[T]:
    v: T

    def __init__(self, v: Own[T]) -> None:
        self.v = v

    @dispatch
    @readonly
    def __neg__(self) -> int32:
        return 1

    # Answers only where the type argument has a `size`; the other result type
    # shows which variant the compiler picked.
    @dispatch
    @readonly(False)
    def __neg__[T: Sized](self) -> str:
        return "sized"


class Sum:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n

    def __add__(self, o: readonly[Sum]) -> int32:
        return self.n + o.n

    # Takes no Sum, so it does not compete for `Sum + Sum`.
    def __radd__(self, k: int32) -> int32:
        return k * 100 + self.n


class Factor:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n

    def __rmul__(self, o: readonly[Sum]) -> int32:
        return o.n * self.n


def generic(s: readonly[Cup[str]], n: readonly[Cup[int32]]) -> None:
    a = -n  # tpyc: type(int32)
    print("generic", s + 1, -s, n + 2, a)  # tpyc: ok


def generic_body[T](c: readonly[Cup[T]]) -> int32:
    print("generic body", c + 4)  # tpyc: ok
    return 0


def inherited(c: readonly[Child]) -> None:
    print("inherited", c + 1, 1 + c, -c)  # tpyc: ok


def not_copyable(t: readonly[Token], w: Token) -> None:
    same = +t  # tpyc: ok
    w.n = 60
    print("nocopy", t + 1, 1 + t, same.n)  # tpyc: ok


def unmet_bound(g: readonly[Gated[Token]], m: Gated[Token]) -> None:
    a = -g  # tpyc: type(int32)
    b = -m  # tpyc: type(int32)
    print("unmet bound", a, b)


def two_readonly(a: readonly[Sum], b: readonly[Sum], f: readonly[Factor]) -> None:
    print("two readonly", a + b, 1 + b)  # tpyc: ok
    # Only the right operand's class has the operator.
    print("right class alone", a * f)  # tpyc: ok


def main() -> None:
    generic(Cup("a"), Cup(3))
    generic_body(Cup("b"))
    inherited(Child(5))
    t = Token(6)
    not_copyable(t, t)
    unmet_bound(Gated(Token(1)), Gated(Token(1)))
    two_readonly(Sum(1), Sum(2), Factor(3))
