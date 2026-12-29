"""The types of THIR. A type describes a value: which kind of thing it is, never
how a target stores or passes it. What a class or function consists of is said
by its declaration (`decls`), and what a body does by its nodes (`nodes`), which
carry these types."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from typing import ClassVar


@dataclass(frozen=True)
class Type:
    """What kind of value something is: the base of all types.

    A type is never modified, and two that say the same are equal.

      `expensive_to_copy`: a value type whose copy may allocate. Each type states its own;
          one that states none has no answer yet. Asked by the function of this name.
      `view_can_change`: of such a type, whether a variable that looks at the value of another
          one can look at yet another later. A view of a text can, a reference cannot.
      `never_modified`: of such a type, that no operation changes a value of it, so nobody can
          see whether two variables share one.
    """
    expensive_to_copy: ClassVar[bool]
    view_can_change: ClassVar[bool]
    never_modified: ClassVar[bool]


@dataclass(frozen=True)
class FixedInt(Type):
    """A whole number of fixed size, as `int32` or `uint8`.

      `bits`: 8, 16, 32 or 64.
    """
    expensive_to_copy = False
    bits: int
    signed: bool = True


@dataclass(frozen=True)
class Float(Type):
    """A floating-point number: `float`, or `float32` with 32 bits.

      `bits`: 32 or 64.
    """
    expensive_to_copy = False
    bits: int = 64


@dataclass(frozen=True)
class Bool(Type):
    """`bool`: True or False."""
    expensive_to_copy = False


@dataclass(frozen=True)
class Char(Type):
    """`char`: one character of a text."""
    expensive_to_copy = False


@dataclass(frozen=True)
class Str(Type):
    """`str`: a text, which nothing can change."""
    expensive_to_copy = True
    view_can_change = True
    never_modified = True


@dataclass(frozen=True)
class Bytes(Type):
    """`bytes`: a row of bytes, which nothing can change."""
    expensive_to_copy = True
    view_can_change = True
    never_modified = True


@dataclass(frozen=True)
class BigInt(Type):
    """`int` without a limit on its size."""
    expensive_to_copy = True
    view_can_change = False
    never_modified = True


@dataclass(frozen=True)
class Unit(Type):
    """The type of `None` alone: what a function without a result returns."""
    expensive_to_copy = False


@dataclass(frozen=True)
class ClassId:
    """The name of a class or protocol in the whole program, as `builtins.list`.

      `module`: the module it is known by.
      `name`: its name inside the module, with those it stands in (`Outer.Inner`).
    """
    module: str
    name: str


@dataclass(frozen=True)
class ClassType(Type):
    """An object or a value of a class, as `P`, `list[int32]` or `StrView`.

    With the id of a protocol, as `Iterator[int32]`: an object whose class is not
    known, only that it has the protocol; or in a bound, what has to have it.

      `args`: one for each type parameter of the class: a type, or a number where
          the parameter is one, as the length in `Array[int32, 3]`.

    Whether a value of it is expensive to copy, its declaration will say.
    """
    id: ClassId
    args: tuple[Type | int, ...] = ()


@dataclass(frozen=True)
class Ref(Type):
    """A reference to an object that somebody else holds.

    In `def f(p: P)` the parameter `p` is a `Ref(P)`: `f` works on the caller's
    object, not on one of its own.

      `target`: the type of the object it refers to.
      `readonly`: the object cannot be changed through this reference.

    It is no value type, so nobody asks whether it is expensive to copy.
    """
    target: Type
    readonly: bool = False


@dataclass(frozen=True)
class TypeVar(Type):
    """A type parameter used as a type: the `T` in `def first[T](xs: list[T]) -> T`.

    It belongs to the function around it, or to its class. Among the arguments of a
    `ClassType` it may stand for a number, too: the `N` in `Array[T, N]`. In what a
    protocol asks for, `Self` is the type that has the protocol. Whether it is expensive
    to copy depends on what is put in, as for a `Borrowed`.
    """
    name: str


@dataclass(frozen=True)
class Borrowed(Type):
    """A `T` that is lent, not given away: `x` in `def show[T](x: T)`.

    What that is depends on what is put in for `T`: with `int32` the number itself,
    with a class `P` a `Ref(P)`. For a type that is known, the one or the other is
    written at once.

      `target`: the type that is lent.
      `readonly`: where it becomes a `Ref`, that is a readonly one.
    """
    target: Type
    readonly: bool = False


NUMBERS = (FixedInt, Float, BigInt)
INTEGERS = (FixedInt, BigInt)


def target_of(t: Type) -> Type:
    """What a reference refers to; anything else itself."""
    return t.target if isinstance(t, (Ref, Borrowed)) else t


def lent_by(readonly: bool, t: Type) -> Type:
    """The type of a `t` that is reached through a reference, which may be a
    readonly one: then what it refers to is readonly, too."""
    return replace(t, readonly=True) if readonly and isinstance(t, (Ref, Borrowed)) else t


def takes(due: Type, t: Type) -> bool:
    """Whether a `t` may be given where a `due` is due: a reference that may
    change the object also where a readonly one is."""
    return t == due or lent_by(True, t) == due


def substitute(t: Type, args: Mapping[str, Type | int], by_value: Callable[[Type], bool]) -> Type:
    """`t` with its type parameters replaced. `by_value`: whether a value of the
    type is given itself where a `Borrowed` is due."""
    if isinstance(t, TypeVar):
        to = args.get(t.name, t)
        return to if isinstance(to, Type) else t
    if isinstance(t, Ref):
        return Ref(substitute(t.target, args, by_value), t.readonly)
    if isinstance(t, Borrowed):
        target = substitute(t.target, args, by_value)
        if by_value(target):
            return lent_by(t.readonly, target)
        return (Borrowed if isinstance(target, TypeVar) else Ref)(target, t.readonly)
    if isinstance(t, ClassType):
        # A number parameter (`N` of `Array[T, N]`) stands as `TypeVar` too.
        return ClassType(t.id, tuple(
            a if isinstance(a, int)
            else args.get(a.name, a) if isinstance(a, TypeVar)
            else substitute(a, args, by_value) for a in t.args))
    return t
