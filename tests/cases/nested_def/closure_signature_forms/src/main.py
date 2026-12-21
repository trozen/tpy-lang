# How a nested def's and a lambda's parameters and result are spelled: the
# plain form of each parameter kind, and module-level closures whose own
# names hide a type their signature spells.
from typing import Callable
from tpy import int32, Fn, readonly
from fixtures import P
import part_aliases
import part_error_forms
import part_errors
import part_lambdas
import part_members
import part_rebound
import part_records


class A:
    def __init__(self, n: int32) -> None:
        self.n = n


class B:
    def __init__(self, n: int32) -> None:
        self.n = n


type Val = int32 | str
type Shape = A | B


def function(xs: list[int32], p: P) -> None:
    # A mutable and a readonly reference, a record, a view.
    def total(v: list[int32], r: readonly[list[int32]], q: P, s: str) -> int32:
        v.append(7)
        q.n += 1
        return len(v) + len(r) + q.n + len(s)

    # No result: the closure spells none.
    def bump(q: P) -> None:
        q.n += 10

    # A borrowed result aliases the argument.
    def same(q: P) -> P:
        return q

    print("function", total(xs, xs, p, "ab"))
    bump(p)
    same(p).n += 100


def choose(n: int32) -> Val:
    if n > 0:
        return "ok"
    return n


def apply(f: Fn[[int32, list[Shape]], int32], v: list[Shape]) -> int32:
    return f(7, v)


def apply_std(f: Callable[[int32, list[Shape]], int32], v: list[Shape]) -> int32:
    return f(7, v)


def apply_one(f: Fn[[list[Shape]], int32], v: list[Shape]) -> int32:
    return f(v)


def grow(v: list[Shape]) -> int32:
    v.append(A(0))
    return len(v)


numbers: list[int32] = [1, 2]
record = P(1)
function(numbers, record)
print("function after", numbers, record.n)

# A module-level lambda's result is the module's union alias.
pick: Callable[[int32], Val] = lambda n: choose(n)
picked = pick(2)
print("module result", picked)

# A parameter named like a member of the aliased union it stands beside.
shapes: list[Shape] = [A(1), B(2)]
print("module formal", apply(lambda A, q: A + grow(q), shapes), len(shapes))
print("module formal std", apply_std(lambda A, q: A + grow(q), shapes), len(shapes))

# An enclosing variable named like a member of the aliased union.
print("module comp", [apply_one(lambda q: grow(q), shapes) + A for A in range(3)], len(shapes))
print("module genexpr", sum(apply_one(lambda q: grow(q), shapes) + A for A in range(3)), len(shapes))

part_lambdas.main()
part_members.main()
part_rebound.main()
part_records.main()
part_aliases.main()
part_errors.main()
part_error_forms.main()
