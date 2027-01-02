"""The declarations of THIR. A declaration says what a function, class, protocol or
global of the program consists of. The values in it are described by types
(`types`), and the body of a function is made of nodes (`nodes`)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import Enum

from .nodes import Body, FuncId, Global, Value
from .types import ClassId, ClassType, Type, TypeVar


@dataclass(frozen=True)
class ParamDecl:
    """A parameter of a function: `n` in `def f(n: int32)`.

      `owned`: it takes the value over, as `s: Own[str]` does. The type alone does
          not say it: `s: str` has the same one. An object that is given by itself
          is always owned, a reference never.
      `default`: the start value (`is_start_value`) that a call which leaves the argument out
          passes, written down there as any other: a call lists all of them. It reads only
          constants. None: the function gives none, or one that cannot be said here.
    """
    name: str
    type: Type
    owned: bool = False
    default: Value | None = None


class LocalKind(Enum):
    """Where a local variable comes from.

      `NAMED`: the source names it.
      `HIDDEN`: the source does not; it holds a value between two steps. It is
          stored at exactly one place in the body.
      `FLAG`: a hidden bool that remembers which way the body went, as whether a
          loop ran to its end. It is stored at one place or more.
    """
    NAMED = "named"
    HIDDEN = "hidden"
    FLAG = "flag"


@dataclass(frozen=True)
class LocalDecl:
    """A local variable of a function: `n` in `n = len(xs)`. The parameters are not
    among the locals."""
    name: str
    type: Type
    kind: LocalKind = LocalKind.NAMED


@dataclass(frozen=True)
class FieldDecl:
    """A field of a class: `x` in `class P: x: int32`.

      `default`: the start value (`is_start_value`) that the field of a new object holds
          until a constructor stores it: the 3 of `x: int32 = 3`. It reads only constants.
          None: the class gives none.
    """
    name: str
    type: Type
    default: Value | None = None


class ParamKind(Enum):
    """What may be put in for a type parameter.

      `ANY`: any type.
      `VALUE`: a value type only, as `int32` or `str`: `T: ValueType`.
      `OBJECT`: a class of objects only, or a reference to one: `T: ReferenceType`.
      `NUMBER`: a number that is not negative: the `N` in `Array[T, N]`.
    """
    ANY = "any"
    VALUE = "value"
    OBJECT = "object"
    NUMBER = "number"


@dataclass(frozen=True)
class TypeParam:
    """A type parameter of a function, class or protocol: the `T` in `class Box[T]`.

    `def show(x: Looks)` with a protocol `Looks` has one, too, which the source does
    not name: `x` may be of any type that has the protocol.

      `kind`: what may be put in for it.
      `bound`: what that has to be besides: the class named here or one below it, a
          class with what the protocol named here asks for, a built-in type, or what
          another type parameter is. None: nothing is asked.

    The two are independent answers: with a protocol as its bound a `T` may still be
    of the kind `ANY`. The argument of a protocol says who owns what its methods
    hand out: with `Iterable[T]` as the bound a loop is given each element for good,
    with `Iterable[Borrowed(T)]` it is only lent them. A `NUMBER` has no bound, no bound
    is a reference, and none leads back to its own parameter.
    """
    name: str
    kind: ParamKind = ParamKind.ANY
    bound: Type | None = None


# ---------------------------------------------------------------- effects

@dataclass(frozen=True)
class Argument:
    """What a call gives for one parameter: in `xs[i]`, called as `__getitem__(xs, i)`,
    the `i` is `Argument(1)`.

      `number`: the position of the parameter, `self` included, from 0.
    """
    number: int


@dataclass(frozen=True)
class Element:
    """One step of a path, from a container to an element of it: the `[i]` of `xs[i]`.

      `index`: which one: this number, or the one that a call gives for a parameter,
          which is a whole number then. None: any of them.
    """
    index: int | Argument | None = None


Step = str | Element


@dataclass(frozen=True)
class Result:
    """What the function returns, as the start of a path."""


@dataclass(frozen=True)
class Path:
    """A part of something a function can reach, by the way that leads there:
    `self.items[i].name` is `Path(0, ("items", Element(Argument(1)), "name"))`.

      `root`: where it starts: the number of a parameter, a global, or the result.
      `steps`: the fields and elements passed on the way, at most `LIMIT` of them.
          Without steps it is all of the root.

    A longer way is an `AnyPath`.
    """
    root: int | Global | Result
    steps: tuple[Step, ...] = ()

    LIMIT = 3

    def __post_init__(self) -> None:
        if len(self.steps) > self.LIMIT:
            raise ValueError(f"a path has at most {self.LIMIT} steps; a longer one is an AnyPath")


@dataclass(frozen=True)
class AnyPath:
    """A field or element of every object of a class: `next` of any `Link`, whichever
    one that is. It says what is left of a way too long for a `Path`.

      `owner`: the class.
      `step`: the name of the field, or the element.
    """
    owner: ClassId
    step: Step


class Change(Enum):
    """How something is changed.

      `REPLACES`: it gets another value: `xs[0] = p`.
      `RESIZES`: elements are added or removed: `xs.append(p)`.
    """
    REPLACES = "replaces"
    RESIZES = "resizes"


class Failure(Enum):
    """A kind of failure: how a call or a calculation can go wrong, where that is not
    one known message. `a + b` can fail by `CHECK`, a call of unknown code by `ANY`.

      `CHECK`: only by one of the checks that arithmetic has.
      `ANY`: in any way.
    """
    CHECK = "check"
    ANY = "any"


@dataclass(frozen=True)
class Effects:
    """What a call of a function does: for `list.append(self, x)`, that it adds to `self`
    and keeps `x` there. A native function has it from its declaration; for one with a
    body MIR works it out.

      `known`: it does nothing beside what is said here, except run the methods of
          the classes it is given. False: it may do anything else, too.
      `reads`: the parts it looks at.
      `writes`: the parts it changes, and how.
      `keeps`: pairs (holder, part): from the call on the holder refers to the part.
      `result_from`: the parts that what it returns may refer to.
      `output`: it writes something out, as `print` does.
      `fails`: how it can fail: with one of these fixed texts, `CHECK` or `ANY`.

    Every path leads to something there is: a parameter, field or global that is
    declared.
    """
    known: bool = False
    reads: frozenset[Path | AnyPath] = frozenset()
    writes: frozenset[tuple[Path | AnyPath, Change]] = frozenset()
    keeps: frozenset[tuple[Path | AnyPath, Path | AnyPath]] = frozenset()
    result_from: frozenset[Path | AnyPath] = frozenset()
    output: bool = False
    fails: frozenset[str | Failure] = frozenset({Failure.ANY})


# ----------------------------------------------------------- declarations

class BindingKind(Enum):
    """What the text of a `Binding` is.

      `TEMPLATE`: a piece of code, with placeholders for the arguments.
      `FUNCTION`: the name of a function.
      `METHOD`: the name of a method, called on the first argument.
      `TYPE`: the name of a type.
    """
    TEMPLATE = "template"
    FUNCTION = "function"
    METHOD = "method"
    TYPE = "type"


@dataclass(frozen=True)
class Binding:
    """How one output spells something it provides itself: for C++, `list.append` is
    the method `push_back`.

      `kind`: what `text` is.
      `text`: as declared in the source, its placeholders still open.
    """
    kind: BindingKind
    text: str


class FunctionKind(Enum):
    """What kind of function it is.

      `FUNCTION`: a plain one, or one in a class that has no `self`.
      `METHOD`: one of a class or protocol, with `self` as its first parameter.
      `INIT`: a constructor: `self` is a reference to the object being built, and
          it returns nothing.
    """
    FUNCTION = "function"
    METHOD = "method"
    INIT = "init"


@dataclass(frozen=True)
class NativeFunction:
    """What stands in place of a body where the outputs provide the function
    themselves, as for `list.append`.

      `effects`: what it does, since no body shows it.
      `bindings`: how an output spells it, by the name of the output (`cpp`). None
          for a constructor that has only the name of its class.
      `adopts`: the numbers of the parameters whose value the result may take over, as `+`
          does with its left text: `t + x` may be the memory of `t`, made longer. So a
          result of a type that is expensive to copy is a value of its own.
    """
    effects: Effects = Effects()
    bindings: Mapping[str, Binding] = field(default_factory=dict)
    adopts: frozenset[int] = frozenset()


@dataclass(frozen=True)
class FunctionDecl:
    """A function, method or constructor: `def area(w: int32) -> int32: ...`.

      `params`: with `self` as the first of a method or constructor.
      `result`: what it returns, `Unit` where that is nothing.
      `body`: its statements; or a `NativeFunction`, where the outputs provide it; or
          None: a method that a protocol asks for, or a function whose body is not
          lowered. The constructor of a class of the program that declares none has a
          body, too: it stores a new object to each field with an object.
      `type_params`: those of its class or protocol, then its own.
      `locals`: its local variables, without the parameters.
      `noalloc`: the source promises that it allocates nothing.
      `may_interrupt`: running it may come to a place where a Ctrl-C is raised. Every maker
          says it, as no value is right for one that forgot to ask.
      `lines`: the source line of a node, by the number of the node.

    Parameters and locals have different names. A function that a protocol asks for
    has no body.
    """
    id: FuncId
    params: tuple[ParamDecl, ...]
    result: Type
    body: Body | NativeFunction | None
    kind: FunctionKind = FunctionKind.FUNCTION
    type_params: tuple[TypeParam, ...] = ()
    locals: tuple[LocalDecl, ...] = ()
    noalloc: bool = False
    may_interrupt: bool = field(kw_only=True)
    lines: Mapping[int, int] = field(default_factory=dict)

    @property
    def native(self) -> NativeFunction | None:
        return self.body if isinstance(self.body, NativeFunction) else None

    @property
    def statements(self) -> Body:
        return self.body if isinstance(self.body, tuple) else ()


@dataclass(frozen=True)
class NativeClass:
    """What stands in place of the fields where only the outputs know what an object
    of the class holds, as for `list`.

      `bindings`: how an output spells the class, by the name of the output (`cpp`).
      `carries_ref`: an object of it may refer to others that it does not own,
          whatever its type arguments are, as a view does. Without it only what is
          put in for its type parameters can.
      `fixed_array`: a `Construct` makes it directly from its elements. It has two
          type parameters: the type of the elements, and how many there are.
      `like`: the `Str` or `Bytes` that its objects convert from and to, as those of
          `StrView` do with `str`. No two classes with `carries_ref` are like the same one.
    """
    bindings: Mapping[str, Binding] = field(default_factory=dict)
    carries_ref: bool = False
    fixed_array: bool = False
    like: Type | None = None

    @property
    def view_of(self) -> Type | None:
        """The `like` whose values its objects look at. `String` and `bytearray`, which
        are like one, too, hold a value of their own."""
        return self.like if self.carries_ref else None


@dataclass(frozen=True)
class ClassDecl:
    """A class of the program or the library: `class P: x: int32`.

      `fields`: in the order in which `__init__` stores them first; or a `NativeClass`,
          where only the outputs know what an object holds.
      `value`: a value type: a variable has a value of its own, as with a number,
          and never shares one object with another variable.
      `copyable`: the type parameters whose types have to be copyable for an object
          of the class to be: `("T",)` for `list[T]`, `()` where it always is. None:
          no object of it can be copied.
      `home`: the module an output declares it in, where that is not the one in its
          id.

    What belongs to a class is not listed here: its methods and constructors are the
    functions with this class as their owner, its class variables the globals. A
    class with a `__copy__` is copied by a call of that alone.
    """
    id: ClassId
    type_params: tuple[TypeParam, ...] = ()
    fields: tuple[FieldDecl, ...] | NativeClass = ()
    value: bool = False
    copyable: tuple[str, ...] | None = None
    home: str | None = None

    @property
    def native(self) -> NativeClass | None:
        return self.fields if isinstance(self.fields, NativeClass) else None

    @property
    def known_fields(self) -> tuple[FieldDecl, ...]:
        return self.fields if isinstance(self.fields, tuple) else ()


# The type of the object that has a protocol, in what the protocol asks for.
SELF = TypeVar("Self")


@dataclass(frozen=True)
class ProtocolDecl:
    """A protocol: what a class has to have to be used where the protocol is asked for,
    as `class Looks(Protocol): def look(self) -> str: ...`.

      `extends`: the protocols whose methods it asks for as well.

    What it asks for are the functions with this protocol as their owner. They have
    no body, and `self` in them is an object of the type `SELF`: the class that has
    the protocol. It extends protocols only, and never itself.
    """
    id: ClassId
    type_params: tuple[TypeParam, ...] = ()
    extends: tuple[ClassType, ...] = ()


@dataclass(frozen=True)
class BuiltinDecl:
    """A built-in type as the library declares it: `@native("::tpy::BigInt") class int`.

      `id`: the class. Functions with it as their owner are the methods of the type.
      `type`: the type that the class is: one that THIR has for itself, never a
          `ClassType`. No other class is the same one.
      `bindings`: how an output spells the type, by the name of the output (`cpp`).

    A view of its values is a class of its own, with a name of its own: `StrView` for
    `str` (`NativeClass.view_of`).
    """
    id: ClassId
    type: Type
    bindings: Mapping[str, Binding] = field(default_factory=dict)


@dataclass(frozen=True)
class GlobalDecl:
    """A name of a module, `limit` in a top-level `limit = 3`, or a class variable.

      `place`: the name, as nodes use it.
      `final`: the name never gets another value. The object behind it may still
          change.
      `bindings`: how an output spells it, by the name of the output (`cpp`), where
          the outputs provide it.
      `value`: the start value (`is_start_value`) that a class variable, and a constant of
          a module, has before any code runs. What it reads has one, too. None for a name
          of a module whose code stores to it, and for what the outputs provide.

    Only the code of its module stores to a final one, at one place that is in no
    loop; the `value` counts as that.
    """
    place: Global
    type: Type
    final: bool = False
    bindings: Mapping[str, Binding] = field(default_factory=dict)
    value: Value | None = None


@dataclass(frozen=True)
class Module:
    """A module of the program, by its name.

      `code`: the function that runs its top-level statements. It belongs to the
          module, takes nothing and returns nothing. None: there is nothing to run.
    """
    name: str
    code: FuncId | None = None


@dataclass(frozen=True)
class Program:
    """Everything that is compiled together: the user's modules and what they use of
    the library.

      `modules`: every module that something here is declared in.
      `globals`: the class variables among them.
      `entry`: the module whose code the program starts with.
      `builtins`: every built-in type that the library declares, also one that nothing
          here names: an output may need it, as the `int64` for the quotient of two
          `int32`. For the same reason the classes of their views are among `classes`.

    The code of another module is run by a call of it where the source imports it,
    and runs once. The order of `modules`, `functions`, `classes`, `protocols`,
    `globals` and `builtins` means nothing.
    """
    modules: tuple[Module, ...]
    functions: tuple[FunctionDecl, ...]
    classes: tuple[ClassDecl, ...]
    protocols: tuple[ProtocolDecl, ...]
    globals: tuple[GlobalDecl, ...]
    entry: str
    builtins: tuple[BuiltinDecl, ...] = ()
