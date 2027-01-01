"""The nodes of THIR, 25 of them: 4 places, 12 values and 9 statements. A node is
a piece of the body of a function and says what the program does there, in
Python's order, never how a target spells it, where something is stored or how
long it lives. The values it works with are described by types (`types`), the
functions and names it uses are declared (`decls`)."""

from __future__ import annotations

import struct
from collections.abc import Iterator
from dataclasses import dataclass, field, fields
from enum import Enum
from typing import TypeGuard

from .types import Type


@dataclass(frozen=True)
class FuncId:
    """The name of a function in the whole program, as nodes and declarations use it.

      `module`: the module it belongs to.
      `owner`: the class or protocol it is declared in, None outside of one.
      `overload`: its number among the functions of this name there, in the order of
          the source; those that have no THIR are counted, too.

    The number holds within one compile and is never kept beyond it.
    """
    module: str
    owner: str | None
    name: str
    overload: int = 0


@dataclass(frozen=True)
class Node:
    """A piece of the body of a function: the base of places, values and statements.

    A node is never modified: who wants another body builds new nodes.
    """


@dataclass(frozen=True)
class Place(Node):
    """Something that can be read, stored to or referred to: `n`, `p.x`."""


@dataclass(frozen=True)
class Value(Node):
    """Something that is worked out and gives a value: `n + 1`, `f(x)`.

      `number`: unique among the values and statements of its function. The analysis
          keys its answers by it. None: not numbered yet (`number` does it).

    The number is no part of equality: two nodes that say the same are equal
    wherever they stand. Either all in a function have one or none has.
    """
    number: int | None = field(default=None, compare=False, kw_only=True)


@dataclass(frozen=True)
class Stmt(Node):
    """A step of a body that gives no value: `n = 1`, `return n`.

      `number`: as that of a `Value`, and unique together with those.
    """
    number: int | None = field(default=None, compare=False, kw_only=True)


Body = tuple[Stmt, ...]


# ----------------------------------------------------------------- places

@dataclass(frozen=True)
class Local(Place):
    """A parameter or local variable of the function: `n`."""
    name: str


@dataclass(frozen=True)
class Global(Place):
    """A name of a module, `limit` in `config.limit`, or a class variable.

      `owner`: the class whose variable it is, None for a name of the module.
    """
    module: str
    owner: str | None
    name: str


@dataclass(frozen=True)
class Field(Place):
    """A field of an object: `p.x`.

      `place`: the object. Where `p` is a `Ref` that is `Pointee(Read(Local("p")))`,
          since a reference has no fields itself.
    """
    place: Place
    name: str


@dataclass(frozen=True)
class Pointee(Place):
    """The object that a reference refers to: where `p` is a `Ref(P)`, the `P` itself,
    `Pointee(Read(Local("p")))`.

      `value`: the reference. It has to be a `Ref`; a `Borrowed(T)`, which may be a
          value, is not followed.

    It never calls anything: a `__deref__` of the program is a `Call`.
    """
    value: Value


# ----------------------------------------------------------------- values

def float_bits(v: float) -> int:
    bits: int = struct.unpack("<Q", struct.pack("<d", v))[0]
    return bits


@dataclass(frozen=True)
class Literal(Value):
    """A constant: `3` or `"no"`.

      `type`: which type the constant has: a `3` may be an `int32` or a `BigInt`.
          The value has to be one of the type, exactly: no `float32` is 0.1, the next
          one is 0.10000000149011612.

    Two are equal only if they are the same constant of the same type: `1`, `1.0`
    and `True` are three, `0.0` and `-0.0` two, and a nan is equal to the same nan.
    """
    value: int | float | bool | str | bytes | None
    type: Type

    # Python has 1 == 1.0 == True and 0.0 == -0.0, and no nan equal to another.
    def _constant(self) -> tuple[object, ...]:
        v = self.value
        return type(v), float_bits(v) if isinstance(v, float) else v, self.type

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, Literal):
            return NotImplemented
        return self._constant() == other._constant()

    def __hash__(self) -> int:
        return hash(self._constant())


@dataclass(frozen=True)
class Read(Value):
    """The value that a place holds at this moment: `n` in `n + 1`. The place keeps it.

    Only a value can be read, such as a number, a text or a reference. An object, or a
    `T` that may be one, is moved, borrowed or copied. A value that cannot be copied is
    moved or borrowed.
    """
    place: Place


@dataclass(frozen=True)
class Move(Value):
    """What a place holds, taken out of it: `p` in `return p`, where `p` holds a `P` of
    its own. The place no longer has it.

    Objects and values can be moved, but nothing through a readonly reference.
    """
    place: Place


@dataclass(frozen=True)
class Borrow(Value):
    """A reference to what is in a place: the argument in `f(p)`, where `p` holds a `P`
    of its own and `f` is only lent it. It gives a `Ref(P)`.

    Any place can be referred to, one with a number included. A variable that is a
    reference itself is not borrowed to pass it on but read. What is borrowed
    through a readonly reference is a readonly one.
    """
    place: Place


@dataclass(frozen=True)
class Copy(Value):
    """A second object, equal to the first: `copy(p)`, or a copy that Python does not
    make and the compiler warns about.

      `value`: a reference to the first one.

    It is for objects, and for a `T` that may be one; a value is just read. The
    class has to allow it, and one with a `__copy__` is copied by a `Call` of that.
    """
    value: Value


class Operation(Enum):
    """The built-in operations of an `Op`. All take two operands but `NEG`, `INVERT`
    and `NOT`.

      `FLOORDIV`, `TRUEDIV`: `//` and `/`.
      `SHL`, `SHR`: `<<` and `>>`.
      `INVERT`: `~`, on the bits of a number; `NOT` is for a bool.
    """
    ADD = "add"
    SUB = "sub"
    MUL = "mul"
    FLOORDIV = "floordiv"
    TRUEDIV = "truediv"
    MOD = "mod"
    POW = "pow"
    BITAND = "bitand"
    BITOR = "bitor"
    BITXOR = "bitxor"
    SHL = "shl"
    SHR = "shr"
    NEG = "neg"
    INVERT = "invert"
    EQ = "eq"
    NE = "ne"
    LT = "lt"
    LE = "le"
    GT = "gt"
    GE = "ge"
    NOT = "not"


class Check(Enum):
    """What an operation makes sure of at run time. Where a check that it can have is
    missing, it is known that this cannot fail. It never means that the number wraps
    around or that the error is ignored.

      `OVERFLOW`: the result fits its type.
      `ZERO_DIVISION`: the divisor is not zero.
      `RANGE`: the number to shift by or the power is one that this can be done with,
          so not negative.
    """
    OVERFLOW = "overflow"
    ZERO_DIVISION = "zero_division"
    RANGE = "range"


class LogicOp(Enum):
    """The two of a `Logic`: `and` and `or`."""
    AND = "and"
    OR = "or"


@dataclass(frozen=True)
class Op(Value):
    """Built-in arithmetic or a comparison: `a + b`, `a < b`. It gives a new value, which
    refers to none of the operands. What a class defines itself (`__add__`) is a
    `Call`.

      `op`: which operation: `ADD` for `+`, `LT` for `<`.
      `args`: the operands, all of one type. In arithmetic it is that of the result, too;
          only `/` of two whole numbers gives a `float`, the one next to the exact quotient.
          `&`, `|` and `^` are those of whole numbers, not of bools.
          Shifts and powers have no such rule yet.
      `checks`: what is checked at run time. Only what this operation can need with
          these operands and this result: `/` is too large for a `float` only of two `int`.
      `type`: the type of the result: a bool for a comparison.

    Each operation on floats is rounded to its type by itself. No output makes one of
    two, as of `a * b + c`.
    """
    op: Operation
    args: tuple[Value, ...]
    checks: frozenset[Check]
    type: Type


@dataclass(frozen=True)
class Convert(Value):
    """The same value as another type: an `int32` given where an `int64` is due, a
    `str` where a `StrView` is.

      `value`: what is converted. A value, such as a `str` or a `String`, is given as it
          is; of an object, such as a `bytearray`, either a reference or the object
          itself, when it is a new one.
      `type`: the type it gets.
      `checked`: at run time it is made sure that the new type has the value, if it is a
          whole number, and a number next to it if it is a float: an `int` may be too large
          for that. False: it is known that it has.

    A float that becomes a whole number loses its fraction first: 2.5 gives 2, -2.5 gives
    -2. A number that becomes a float gives the one next to it, which may be another number.

    It converts between any two numbers, a bool to a number (never a number to a bool:
    `bool(x)` asks whether it is not 0), and within one family: str, char and the
    classes `like` a str, or bytes and the classes `like` it. What it gives may
    refer to `value`, as a view does to its text.
    """
    value: Value
    type: Type
    checked: bool = False


@dataclass(frozen=True)
class Logic(Value):
    """`a and b`, `a or b`, of two bools.

      `b`: runs only when `a` does not decide it.

    An `a or b` that gives one of two objects is a `Choose` in a `Block`.
    """
    op: LogicOp
    a: Value
    b: Value


@dataclass(frozen=True)
class Fixed:
    """The target of a call of one known function: `f(x)`, `xs.append(p)`.

      `new`: the call makes an object, as `P(3)` does: `func` is a constructor,
          `self` is not among the arguments, and the value of the call is the object.
    """
    func: FuncId
    new: bool = False


class Elements(Enum):
    """What happens to the elements of a container that is given to a parameter that
    wants them for good, as `ys` in `xs.extend(ys)`.

      `COPIED`: the container only lends them, so each is copied.
      `NOTHING`: nothing is copied: they are handed over, or are values.
      `DEPENDS`: the one or the other, by what is put in for a type parameter.
    """
    COPIED = "copied"
    NOTHING = "nothing"
    DEPENDS = "depends"


@dataclass(frozen=True)
class Call(Value):
    """A call of a function, method or constructor: `f(x)`, `xs.append(p)`, `P(3)`.

      `target`: what is called.
      `type_args`: what is put in for each type parameter of the function, those of
          its class first.
      `args`: one for every parameter, `self` and defaults included, in the order of
          the parameters.
      `type`: what the call gives: what the function declares, with the type
          arguments put in. Where that comes from something readonly it is a
          readonly reference.
      `elements`: pairs (number in `args`, what happens): for every argument whose
          parameter wants the elements for good, and for no other.
      `order`: the order that the arguments run in, by their numbers in `args`, where it
          is not that of the parameters. `two(b=f(), a=g())` has `args` (g(), f()) and
          `order` (1, 0), as Python runs `f()` first. An omitted default is a constant,
          for which it does not matter: it stands last.

    With the target `Fixed(.., new=True)` the parameter `self` has no argument. An
    index that is known to be in range is given to the function of the library that
    does not check it.
    """
    target: Fixed
    type_args: tuple[Type | int, ...]
    args: tuple[Value, ...]
    type: Type
    elements: tuple[tuple[int, Elements], ...] = ()
    order: tuple[int, ...] | None = None


@dataclass(frozen=True)
class Construct(Value):
    """An object made from parts that are ready: a class from its fields, or a fixed
    `Array` from its elements, as for `[a, b]`.

      `type`: what is made.
      `args`: one for each field or element, in their order.

    It runs no code of the program or the library, so it is no call of a
    constructor, and it allocates nothing.
    """
    type: Type
    args: tuple[Value, ...]


@dataclass(frozen=True)
class Choose(Value):
    """One of two values: `a if cond else b`. Only the chosen one runs.

    Both have one type, except that one may be a readonly reference; then what it
    gives is readonly.
    """
    cond: Value
    a: Value
    b: Value


@dataclass(frozen=True)
class Block(Value):
    """Some statements and then a value, where the source has one expression that needs
    steps before it, or a call of a macro that gives statements. The value of one that has no
    result is `None`, or what its last statement works out: nobody uses it.

    Nothing jumps out of it: no return, and no break or continue of a loop around.
    """
    body: Body
    value: Value


# ------------------------------------------------------------- statements

@dataclass(frozen=True)
class Store(Stmt):
    """An assignment: `n = 1`, `p.x = f()`.

    The value runs first, then what the place goes through (the `g()` in
    `g().x = f()`). Nothing is stored through a readonly reference.
    """
    place: Place
    value: Value


@dataclass(frozen=True)
class Clear(Stmt):
    """`del n`: the variable has no value any more."""
    local: Local


@dataclass(frozen=True)
class ExprStmt(Stmt):
    """A value that is worked out and not used: `f(x)` on a line of its own."""
    value: Value


@dataclass(frozen=True)
class If(Stmt):
    """`if cond: .. else: ..`. An `elif` is an `If` in `orelse`."""
    cond: Value
    then: Body
    orelse: Body = ()


@dataclass(frozen=True)
class While(Stmt):
    """`while cond: ..`. The `else` of a loop is an `If` after it, on a flag that
    remembers whether the loop ran to its end."""
    cond: Value
    body: Body


class Use(Enum):
    """What a loop does with each element that it gives to its variable.

      `BORROWS`: the variable refers to the element.
      `COPIES`: the element is only lent, and the variable gets a copy.
      `TAKES`: the element is given for good, and the variable has it.
    """
    BORROWS = "borrows"
    COPIES = "copies"
    TAKES = "takes"


@dataclass(frozen=True)
class Walk:
    """What a `for x in xs` goes over: something with an `__iter__`.

      `value`: what is walked, as `__iter__` takes it.
      `iter`: its `__iter__`, which runs once and gives the iterator.
      `next`: the `__next__` of the iterator, which gives one element.
      `iter_args`, `next_args`: the type arguments of these two.
      `element`: what a step gives. Out of something readonly it is no reference
          that can change it.
      `use`: what the variable of the loop does with it.
      `direct`: an output may go over the elements itself, without `__next__`, as over a
          `list`. It does the same, only faster. Never for a type that is its own
          iterator, because a loop uses that one up.
    """
    value: Value
    iter: FuncId
    next: FuncId
    iter_args: tuple[Type | int, ...]
    next_args: tuple[Type | int, ...]
    element: Type
    use: Use
    direct: bool


@dataclass(frozen=True)
class Count:
    """What a `for i in range(a, b)` goes over: the whole numbers from `start` to before
    `stop`, by `step`. All three have the type of the variable. These are Python's numbers:
    that the one after the last may not fit the type is nothing the program does.

      `step`: where it is 0, the loop raises ValueError, its only error.
    """
    start: Value
    stop: Value
    step: Value


@dataclass(frozen=True)
class ForEach(Stmt):
    """A `for` loop.

      `local`: the variable that gets each element.
      `source`: what it goes over: something that is walked, or numbers.
    """
    local: Local
    source: Walk | Count
    body: Body


@dataclass(frozen=True)
class Break(Stmt):
    """`break`: leaves the loop around it."""


@dataclass(frozen=True)
class Continue(Stmt):
    """`continue`: goes on with the next round of the loop around it."""


@dataclass(frozen=True)
class Return(Stmt):
    """`return value`.

      `value`: None: the function returns nothing.
    """
    value: Value | None = None


# The parts of a node that hold other nodes, in the order they run, which is
# not everywhere the order the fields are written in. The arguments of a call stand
# in that of the parameters all the same: how they run is `operands`.
_ORDER = {Store: ("value", "place"), ForEach: ("source", "local", "body")}
_BODIES = ("body", "then", "orelse")


def _part_names(node: object) -> tuple[str, ...]:
    return _ORDER.get(type(node)) or tuple(f.name for f in fields(node))  # type: ignore[arg-type]


def is_part(x: object) -> TypeGuard[Node | Fixed | Walk | Count]:
    return isinstance(x, (Node, Fixed, Walk, Count))


def split_parts(node: object) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """The names of the parts that run before the node itself acts, and of the
    statement lists it then decides about."""
    names = _part_names(node)
    if not isinstance(node, Stmt):
        return names, ()
    return (tuple(n for n in names if n not in _BODIES),
            tuple(n for n in names if n in _BODIES))


def walk(x: object) -> Iterator[Node]:
    """Every node in `x`, in the order they are numbered."""
    # No recursion: a node would be handed up through every level above it.
    todo: list[tuple[object, bool]] = [(x, False)]
    while todo:
        x, itself = todo.pop()
        if isinstance(x, tuple):
            todo += [(e, False) for e in reversed(x)]
        elif itself and isinstance(x, Node):
            yield x
        elif is_part(x):
            before, after = split_parts(x)
            todo += [(getattr(x, n), False) for n in reversed(after)]
            if isinstance(x, Node):
                todo.append((x, True))
            todo += [(getattr(x, n), False) for n in reversed(before)]
