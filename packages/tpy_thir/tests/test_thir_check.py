"""The checker: the samples pass, and for every rule there are programs that
break that rule and no other."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest
from thir_samples import (
    AREA, ARRAY, BOOL, BUILTINS, EQUATABLE, I32, ITER, ITERABLE, ITERATOR, ITER_SELF, KEEP, LIST,
    LIST_APPEND, LIST_AT, LIST_FROM, LIST_GET, LIST_ITER, LIST_ITER_OWNED, LIST_NEW, P, PICK,
    P_INIT, R, SAMPLES, STR, T, TAKE, UNIT, USE, VIEWS, array_of, borrow, call, declare, func,
    init_of, iterable_of, iterator_of, list_of, main, num, op, over, params, program, read, sample,
    text, through,
)

from tpy_thir import (
    RULES, SELF, AnyPath, Argument, BigInt, Binding, BindingKind, Block, Bool, Borrow, Borrowed,
    Break, BuiltinDecl, Bytes, Call, Change, Char, Choose, ClassDecl, ClassId, ClassType, Clear,
    Construct, Continue, Convert, Copy, Count, Effects, Element, Elements, ExprStmt, Failure,
    Field, FieldDecl, FixedInt, Float, ForEach, FuncId, FunctionDecl, FunctionKind, Global,
    GlobalDecl, If, Index, Literal, Local, LocalDecl, LocalKind, Logic, LogicOp, Module,
    NativeClass, NativeFunction, Move, ParamDecl, ParamKind, Path, Pointee, Program, ProtocolDecl,
    Read, Ref, Result, Return, Stmt, Store, Str, Type, TypeParam, TypeVar, Use, Value, Walk, While,
    check, number,
)
from tpy_thir.queries.typing import Typing

TRUE = Literal(True, BOOL)
OBJECT = ClassType(P)
FROZEN = ClassId("main", "Frozen")  # cannot be copied
OWN = ClassId("main", "Own")  # has a __copy__
TEXT = ClassId("main", "Text")  # its objects are like a str
VIEW, BUFFER = ClassId("main", "View"), ClassId("main", "Buffer")  # and these like a str, a bytes
POINT = ClassId("main", "Point")  # a value type
HOLDER = ClassId("main", "Holder")  # Holder[T]: a T, a list of itself, a reference
PART = ClassId("main", "Part")  # has a field that cannot be copied
SPAN = ClassId("main", "Span")  # Span[T]: does not own its elements
LOCK = ClassId("main", "Lock")  # a value type that cannot be copied
OWN_COPY = FuncId("main", "Own", "__copy__")
CELL = ClassId("main", "Cell")  # Cell[T: ValueType]
BOX = ClassId("main", "Box")  # Box[T: ReferenceType]
SHOWN = ClassId("main", "Shown")  # has a readonly reference to an object
QUEUE = ClassId("main", "Queue")  # gives numbers, when it is given away itself
POINT_INIT = init_of(POINT, ("x", I32))
PART_INIT = declare(FunctionDecl(FuncId("main", "Part", "__init__"),
                                 (ParamDecl("self", Ref(ClassType(PART))),), UNIT, (),
                                 FunctionKind.INIT, may_interrupt=False))
_HOLDER_OF_T = ClassType(HOLDER, (T,))
HOLDER_INIT = declare(FunctionDecl(FuncId("main", "Holder", "__init__"),
                                   (ParamDecl("self", Ref(_HOLDER_OF_T)),), UNIT, (),
                                   FunctionKind.INIT, params("T"), may_interrupt=False))
# `held[T]() -> &T`: an object of any type
HELD = declare(FunctionDecl(FuncId("main", None, "held"), (), Ref(T), None, FunctionKind.FUNCTION,
                            params("T"), may_interrupt=False))
# A constructor that is said to change nothing
P_INIT_RO = declare(FunctionDecl(FuncId("main", "P", "__init__", 2),
                                 (ParamDecl("self", Ref(OBJECT, True)),), UNIT, None,
                                 FunctionKind.INIT, may_interrupt=False))
FUNCTIONS = (POINT_INIT, P_INIT_RO, PART_INIT, HOLDER_INIT, HELD,
             FunctionDecl(FuncId("main", "Queue", "__iter__"),
                          (ParamDecl("self", ClassType(QUEUE), owned=True),), iterator_of(I32),
                          None, FunctionKind.METHOD, may_interrupt=False),
             FunctionDecl(OWN_COPY, (ParamDecl("self", Ref(ClassType(OWN), readonly=True)),),
                          ClassType(OWN), None, FunctionKind.METHOD, may_interrupt=False))
TYPES = (
    ClassDecl(FROZEN, (), NativeClass()),
    ClassDecl(OWN, (), NativeClass(), copyable=()),
    ClassDecl(TEXT, (), NativeClass(like=Str()), copyable=()),
    ClassDecl(VIEW, (), NativeClass(carries_ref=True, like=Str()), value=True, copyable=()),
    ClassDecl(BUFFER, (), NativeClass(like=Bytes()), copyable=()),
    ClassDecl(POINT, (), (FieldDecl("x", I32),), value=True, copyable=()),
    ClassDecl(PART, (), (FieldDecl("f", ClassType(FROZEN)),)),
    ClassDecl(SPAN, params("T"), NativeClass(), copyable=()),
    ClassDecl(HOLDER, params("T"), (FieldDecl("one", T), FieldDecl("more", list_of(_HOLDER_OF_T)),
                               FieldDecl("other", Ref(ClassType(FROZEN)))), copyable=("T",)),
    ClassDecl(LOCK, (), NativeClass(), value=True),
    ClassDecl(CELL, params(T="value"), NativeClass()),
    ClassDecl(BOX, params(T="object"), NativeClass()),
    ClassDecl(SHOWN, (), (FieldDecl("seen", Ref(OBJECT, True)),)),
    ClassDecl(QUEUE, (), NativeClass()))
# x: a number, s: a text, p: an object, q: a reference to one, xs: a list
LOCALS = (LocalDecl("x", I32), LocalDecl("s", STR), LocalDecl("p", OBJECT),
          LocalDecl("q", Ref(OBJECT)),
          LocalDecl("ro", Ref(OBJECT, readonly=True)), LocalDecl("xs", list_of(I32)),
          LocalDecl("big", BigInt()),
          LocalDecl("z", Ref(ClassType(FROZEN))), LocalDecl("arr", array_of(I32, 2)),
          LocalDecl("v", ClassType(VIEW)),
          LocalDecl("raw", Bytes()), LocalDecl("buf", ClassType(BUFFER)),
          LocalDecl("t", ClassType(TEXT)), LocalDecl("own", ClassType(OWN)),
          LocalDecl("pt", ClassType(POINT)),
          LocalDecl("ps", list_of(OBJECT)), LocalDecl("zs", list_of(ClassType(FROZEN))),
          LocalDecl("roxs", Ref(list_of(I32), readonly=True)),
          LocalDecl("rops", Ref(list_of(OBJECT), readonly=True)))


def with_body(*body: Stmt, more: tuple[LocalDecl, ...] = (), result: Type = UNIT) -> Program:
    p = program(*FUNCTIONS, main(*body, locals=(*LOCALS, *more), result=result), classes=TYPES)
    return p


def value(v: Value) -> Program:
    return with_body(ExprStmt(v))


def store(name: str, v: Value) -> Program:
    return with_body(Store(Local(name), v))


def lit(v: float | bool | str, t: Type) -> Literal:
    return Literal(v, t)


def to(t: Type, v: Value) -> Program:
    return value(Convert(v, t))


def declared(f: FunctionDecl) -> Program:
    return program(f)


def walking(target: str, source: Walk | Count) -> Program:
    return with_body(ForEach(Local(target), source, ()))


def change_class(id: ClassId, **changes: object) -> Program:
    p = with_body()
    return replace(p, classes=tuple(replace(c, **changes)  # type: ignore[arg-type]
                                    if c.id == id else c for c in p.classes))


def start(t: Type, default: Value) -> Program:
    """A field of the type `t` that starts with `default`."""
    return change_class(P, fields=(FieldDecl("n", I32), FieldDecl("m", t, default)))


def parameter(default: Value, *globals: GlobalDecl) -> Program:
    """A function whose parameter starts with `default`."""
    fn = FunctionDecl(FuncId("main", None, "with_default"), (ParamDecl("n", I32, False, default),),
                      UNIT, (), may_interrupt=False)
    return replace(with_functions(with_body(), fn), globals=globals)


def change_function(id: FuncId, **changes: object) -> Program:
    p = with_body()
    return replace(p, functions=tuple(replace(f, **changes)  # type: ignore[arg-type]
                                      if f.id == id else f for f in p.functions))


def with_functions(p: Program, *fs: FunctionDecl) -> Program:
    return replace(p, functions=(*p.functions, *fs))


def plain(name: str, **changes: object) -> Program:
    return declared(replace(func(name, body=()), **changes))  # type: ignore[arg-type]


def method(*params: ParamDecl, kind: FunctionKind = FunctionKind.METHOD, owner: str | None = "P",
           result: Type = UNIT, name: str = "") -> Program:
    return declared(FunctionDecl(
        FuncId("main", owner, "__init__", 9) if kind is FunctionKind.INIT and not name else
        FuncId("main", owner, name or "g"), params, result, (), kind, may_interrupt=False))


def with_builtins(p: Program, **types: Type) -> Program:
    """`types`: by the names of their classes in `main`."""
    return replace(p, builtins=tuple(BuiltinDecl(ClassId("main", n), t) for n, t in types.items()))


def effects(of: Type = I32, **changes: Any) -> Program:
    p = with_body()
    f = replace(func("g", body=None), params=(ParamDecl("n", of),),
                body=NativeFunction(Effects(**changes)))
    array_like = ClassDecl(ARRAY_LIKE, params("A", "B"), NativeClass())
    return with_functions(replace(p, classes=(*p.classes, array_like)), f)


def effect(p: Path | AnyPath, of: Type = I32) -> Program:
    return effects(of, reads=frozenset({p}))


ARRAY_LIKE = ClassId("main", "Both")  # Both[A, B]: nobody knows which its elements are
GONE = FuncId("main", None, "gone")
NO_CLASS = ClassType(ClassId("main", "Gone"))
G = Global("main", None, "g")
XS = borrow("xs")
ITERATOR_OF_T = Ref(ClassType(ITERATOR, (T,)))
NUMBERED = replace(number(AREA), id=FuncId("main", None, "area", 1))
_IF, _RETURN = NUMBERED.statements
HIDDEN = LocalDecl("_h", I32, LocalKind.HIDDEN)
FLAG = LocalDecl("_e", BOOL, LocalKind.FLAG)
ME = ParamDecl("self", Ref(OBJECT))
SET_FLAG = Store(Local("_e"), TRUE)
LOOP = While(TRUE, (Break(),))
FLOATS = [Literal(1.0, Float())] * 2

# `first[T](xs: &readonly list[T]) -> borrowed readonly T`
FIRST = declare(FunctionDecl(
    FuncId("main", None, "first"), (ParamDecl("xs", Ref(list_of(T), readonly=True)),),
    Borrowed(T, readonly=True), None, type_params=params("T"), may_interrupt=False))
# `shaped[I](x: borrowed I)`, declared with a protocol
SHAPED = declare(FunctionDecl(FuncId("main", None, "shaped"),
                              (ParamDecl("x", Borrowed(TypeVar("I"))),), UNIT, None,
                              FunctionKind.FUNCTION, params(I=ClassType(EQUATABLE)),
                              may_interrupt=False))
ROH = LocalDecl("roh", Ref(ClassType(HOLDER, (I32,)), True))
# `lent[T](x: borrowed T)`
LENT = declare(FunctionDecl(FuncId("main", None, "lent"), (ParamDecl("x", Borrowed(T)),), UNIT,
                            None, FunctionKind.FUNCTION, params("T"), may_interrupt=False))
LOOKS = declare(replace(SHAPED, id=replace(SHAPED.id, name="looks"),
                        params=(ParamDecl("x", Borrowed(TypeVar("I"), True)),)))
# `code()`: what the statements of module `main` would be
CODE = declare(replace(func("code", body=()), id=FuncId("main", None, "code")))


def coded(code: FuncId | None) -> Program:
    p = program()
    return replace(p, modules=(*p.modules[:-1], Module("main", code)))


# A class whose objects run something where they end, and one with such an object in it
ENDS, AROUND = ClassId("main", "Ends"), ClassId("main", "Around")
END = FunctionDecl(FuncId("main", "Ends", "__del__"), (ParamDecl("self", Ref(ClassType(ENDS))),),
                   UNIT, (), FunctionKind.METHOD, may_interrupt=False)


def end(**changes: Any) -> FunctionDecl:
    return replace(END, **changes)


def ending(*functions: FunctionDecl, copyable: tuple[str, ...] | None = None,
           around: tuple[str, ...] | None = None, value: bool = False) -> Program:
    return program(*functions, classes=(
        ClassDecl(ENDS, (), (), value=value, copyable=copyable),
        ClassDecl(AROUND, (), (FieldDecl("e", ClassType(ENDS)),), copyable=around)))


def func_id(id: FuncId, *body: Stmt) -> FunctionDecl:
    return replace(func("g", body=body), id=id)


SET_G = Store(G, num(1))
COUNT = Global("main", "P", "count")


TOTAL = Global("main", "P", "total")


def variable(g: Global, value: Value | None, *more: GlobalDecl) -> Program:
    return replace(program(), globals=(GlobalDecl(g, I32, value=value), *more))


OTHER_CODE = FuncId("other", None, "code")


def final_global(f: FunctionDecl) -> Program:
    """`g: Final[int32]`, and `f`, which is the code of the module if it is `CODE`."""
    p = coded(CODE.id) if f.id == CODE.id else program()
    return with_functions(replace(p, globals=(GlobalDecl(G, I32, final=True),)), f)


WALKED = ClassId("main", "Walked")  # a protocol of this program
P_ABOVE = ClassId("main", "Above")  # and another


def asked_function(name: str, result: Type, type_params: tuple[TypeParam, ...] = (),
                   body: tuple[Stmt, ...] | NativeFunction | None = None) -> FunctionDecl:
    return FunctionDecl(FuncId(EQUATABLE.module, EQUATABLE.name, name),
                        (ParamDecl("self", Ref(SELF)),), result, body, FunctionKind.METHOD,
                        type_params, may_interrupt=False)


def asked(name: str, result: Type, type_params: tuple[TypeParam, ...] = (),
          body: tuple[Stmt, ...] | NativeFunction | None = None) -> Program:
    """A protocol that asks for one more function."""
    return with_functions(with_body(), asked_function(name, result, type_params, body))


def stepping(name: str = "__iter__", owner: str | None = "list",
             kind: FunctionKind = FunctionKind.METHOD, self: Type = Ref(list_of(T)),
             more: tuple[ParamDecl, ...] = (), over_: Value | None = None) -> Program:
    """A loop whose `iter` is a function of its own."""
    f = FunctionDecl(FuncId("builtins", owner, name, 9), (ParamDecl("self", self), *more),
                     iterator_of(T), None, kind, params("T"), may_interrupt=False)
    return with_functions(walking("x", over(over_ or XS, I32, f.id)), f)


def generic(v: Value, kind: str = "any") -> Program:
    """`def g[T](a: Own[T], b: T) -> Own[T]: return v`"""
    f = FunctionDecl(FuncId("main", None, "g"), (
        ParamDecl("a", T, owned=True), ParamDecl("b", Borrowed(T))), T, (Return(v),),
                     FunctionKind.FUNCTION, params(T=kind), may_interrupt=False)
    return with_functions(with_body(), f, HELD_VALUE)


# `held_value[T: ValueType]() -> borrowed T`
HELD_VALUE = declare(FunctionDecl(FuncId("main", None, "held_value"), (), Borrowed(T), None,
                                  FunctionKind.FUNCTION, params(T="value"), may_interrupt=False))


def lent_t(v: Value) -> FunctionDecl:
    return FunctionDecl(
        FuncId("main", None, "g"),
        (ParamDecl("b", Borrowed(T)), ParamDecl("c", Borrowed(T, readonly=True))),
        Borrowed(T, readonly=True), (Return(v),), type_params=params("T"), may_interrupt=False)


def made_from(source: Type, element: Type, said: Elements | None = Elements.NOTHING,
              literal: bool = False) -> Program:
    """`list[element](source)`, or a list literal whose array is a `source`"""
    v: Value = Construct(source, ()) if literal else Move(Local("source"))
    made = call(LIST_FROM, v, types=(element, source), new=True, elements=said)
    p = with_body(ExprStmt(made), more=(LocalDecl("source", source),))
    # `T` in the function that makes the list is its own.
    return replace(p, functions=tuple(replace(f, type_params=params("T", "I"))
                                      if f.id.name == "f" else f for f in p.functions))


def in_order(*order: int) -> Program:
    return value(replace(call(PICK.id, text("a"), num(1)), order=order))


# `same(p: &P) -> &P`, which gives what it is given
SAME = declare(replace(func("same", ("p", Ref(OBJECT)), result=Ref(OBJECT)),
                       body=NativeFunction(Effects(result_from=frozenset({Path(0)})))))
# `same[T](p: borrowed readonly T) -> borrowed T`: which does not say it
SAME_T = declare(FunctionDecl(
    FuncId("main", None, "same", 1), (ParamDecl("p", Borrowed(T, readonly=True)),), Borrowed(T),
    NativeFunction(Effects(result_from=frozenset({Path(0)}))), type_params=params("T"),
                              may_interrupt=False))


def leaking(name: str, of: Type, step: str | Element, result: Type = Ref(OBJECT)) -> FunctionDecl:
    """It gives a part of what it is given, without saying that it is readonly."""
    return declare(FunctionDecl(FuncId("main", None, name), (ParamDecl("a", of),), result,
                                NativeFunction(Effects(result_from=frozenset({Path(0, (step,))}))),
                                FunctionKind.FUNCTION, may_interrupt=False))


LEAK = leaking("leak", Ref(ClassType(SHOWN)), "seen")
LEAK_ONE = leaking("leak_other", Ref(ClassType(HOLDER, (I32,)), True), "other",
                   Ref(ClassType(FROZEN)))
VALUE_OF = leaking("value_of", Ref(ClassType(SHOWN)), "seen", I32)
ANY_OF = declare(FunctionDecl(
    FuncId("main", None, "any_of"), (ParamDecl("a", Ref(ClassType(HOLDER, (T,)))),), Borrowed(T),
    NativeFunction(Effects(result_from=frozenset({
        Path(0, ("one", Element())), Path(0, (Element(), Element())), AnyPath(P, "n")}))),
    type_params=params("T"), may_interrupt=False))
LEAK_FIRST = leaking("leak_first", Ref(list_of(Ref(OBJECT, True))), Element())


def giving(v: Value) -> Program:
    return with_functions(value(v), SAME, SAME_T)


def to_checked(t: Type, v: Value) -> Program:
    return value(Convert(v, t, checked=True))


# A class that is its own iterator: `__iter__(self) -> Self`, `__next__(self) -> int32`
COUNTING = tuple(FunctionDecl(FuncId("main", "Text", n), (ParamDecl("self", Ref(ClassType(TEXT))),),
                              result, None, FunctionKind.METHOD, may_interrupt=False)
                 for n, result in (("__iter__", Ref(ClassType(TEXT))), ("__next__", I32)))
N = TypeVar("N")
# `sized[N]() -> &Array[int32, N]`
SIZED = declare(FunctionDecl(FuncId("main", None, "sized"), (), Ref(ClassType(ARRAY, (I32, N))),
                             None, FunctionKind.FUNCTION, params(N="number"), may_interrupt=False))
BROKEN: dict[str, dict[str, Program]] = {
    "supported": {
        "call of what a protocol asks for": value(call(
            FuncId(ITERATOR.module, ITERATOR.name, "__next__"), read("x"), types=(I32,),
            gives=I32)),
        "loop over what has a protocol": with_functions(
            with_body(), FunctionDecl(
                FuncId("main", None, "g"), (ParamDecl("i", Borrowed(TypeVar("I"))),), UNIT,
                (ForEach(Local("x"), over(read("i"), I32, ITER), ()),), FunctionKind.FUNCTION,
                params(I=iterable_of(I32)), (LocalDecl("x", I32),), may_interrupt=False)),
    },
    "declared": {
        "local": value(read("nobody")),
        "cleared local": with_body(Clear(Local("nobody"))),
        "cleared, and no local": with_body(Clear(
            Global("main", None, "g"))),  # type: ignore[arg-type]
        "loop into what is no local": with_body(ForEach(
            Field(Local("p"), "n"), Count(num(0), num(1), num(1)), ())),  # type: ignore[arg-type]
        "element of a number in an effect": effect(Path(0, (Element(),))),
        "built-in type twice": with_builtins(with_body(), One=BigInt(), Two=BigInt()),
        "built-in type called like a class": with_builtins(with_body(), P=BigInt()),
        "built-in type called like a protocol": replace(program(), builtins=(
            BuiltinDecl(EQUATABLE, BigInt()),)),
        "module of a built-in type": replace(program(), builtins=(
            BuiltinDecl(ClassId("elsewhere", "int"), BigInt()),)),
        "name of a built-in type": with_builtins(program(), **{"a b": BigInt()}),
        "name of an output of a built-in type": replace(program(), builtins=(BuiltinDecl(
            ClassId("main", "int"), BigInt(), {"c++": Binding(BindingKind.TYPE, "x")}),)),
        "class of a method of a built-in type": method(ParamDecl("self", BigInt()), owner="Whole"),
        "loop target": with_body(ForEach(Local("nobody"), Count(num(0), num(1), num(1)), ())),
        "global": value(Read(Global("main", None, "nobody"))),
        "field": value(Read(Field(Local("p"), "nobody"))),
        "function": value(call(GONE, gives=UNIT)),
        "step of a walk": walking("x", over(XS, I32, GONE)),
        "class": plain("g", result=ClassType(ClassId("main", "Gone"))),
        "class in a value": value(Construct(ClassType(ClassId("main", "Gone")), ())),
        "class of a global": replace(program(), globals=(GlobalDecl(G, NO_CLASS),)),
        "class of a local": with_body(more=(LocalDecl("y", NO_CLASS),)),
        "class of a field": change_class(P, fields=(FieldDecl("n", I32), FieldDecl("m", NO_CLASS))),
        "class behind a Ref": plain("g", result=Ref(NO_CLASS)),
        "class as an argument of a class": plain("g", result=list_of(NO_CLASS)),
        "class as an argument of a call": value(call(LIST_NEW, types=(NO_CLASS,), new=True)),
        "type parameter": plain("g", result=TypeVar("T")),
        "class of a bound": plain("g", type_params=params(I=NO_CLASS)),
        "class inside a bound": plain("g", type_params=params(I=iterable_of(NO_CLASS))),
        "type parameter of a bound": plain("g", type_params=params(I=iterable_of(T))),
        "class of a bound of a class": change_class(CELL, type_params=(
            TypeParam("T", ParamKind.VALUE, NO_CLASS),)),
        "Self in a function": plain("g", result=SELF),
        "Self in a class": method(ME, result=SELF),
        "Self as a type parameter of a protocol's function": asked("again", UNIT, params("Self")),
        "protocol twice": program(protocols=(ProtocolDecl(EQUATABLE),)),
        "protocol called like a class": replace(
            with_body(), protocols=(*program().protocols, ProtocolDecl(LOCK))),
        "protocol above another": program(protocols=(ProtocolDecl(WALKED, (), (NO_CLASS,)),)),
        "name of a protocol": program(protocols=(ProtocolDecl(ClassId("main", "a b")),)),
        "overload": value(call(replace(USE.id, overload=1), text("a"), gives=UNIT)),
        "module": plain("g", id=FuncId("elsewhere", None, "g")),
        "entry": replace(program(), entry="elsewhere"),
        "code of a module": replace(program(), modules=(*program().modules, Module("m", GONE))),
        "module twice": replace(program(), modules=(*program().modules, Module("main"))),
        "function twice": declared(AREA),
        "class twice": program(classes=(
            ClassDecl(ClassId("tpy", "Array"), params("T", N="number"), NativeClass()),)),
        "global twice": replace(program(), globals=(GlobalDecl(G, I32),) * 2),
        "local twice": with_body(more=(LocalDecl("x", STR),)),
        "type parameter twice": plain("g", type_params=params("T", "T")),
        "class of a method": method(ME, owner="Gone"),
        "class of a function of a class": method(kind=FunctionKind.FUNCTION, owner="Gone"),
        "class of a class variable": replace(program(), globals=(
            GlobalDecl(Global("main", "Gone", "n"), I32, value=num(1)),)),
        "parameter of an effect": effect(Path(1)),
        "parameter far behind the last": effect(Path(9)),
        "parameter before the first": effect(Path(-1)),
        "parameter that is an index": effect(Path(0, (Element(Argument(1)),))),
        "global of an effect": effect(Path(G)),
        "class of an effect": effect(AnyPath(ClassId("main", "Gone"), "n")),
        "name of a module": replace(program(), modules=(*program().modules, Module("a.b-c"))),
        "name of a class": program(classes=(ClassDecl(ClassId("main", "a b"), (), NativeClass()),)),
        "name of a class parameter": program(classes=(ClassDecl(
            ClassId("main", "C"), params("T.U"), NativeClass()),)),
        "name of a field": change_class(P, fields=(FieldDecl("n", I32), FieldDecl("a b", I32))),
        "name of a function": declared(func("g.h", body=())),
        "name of a local": with_body(more=(LocalDecl("", I32),)),
        "name of a type parameter": plain("g", type_params=params("T U")),
        "name of a global": replace(program(), globals=(GlobalDecl(
            Global("main", None, "a.b"), I32),)),
        "name of a home": change_class(P, home="a b"),
        "name of an output": plain("g", body=NativeFunction(
            bindings={"c++": Binding(BindingKind.TYPE, "x")})),
        "parameter to take over": plain("g", body=NativeFunction(adopts=frozenset({0}))),
        "field in an effect": effect(Path(0, ("gone",)), Ref(OBJECT)),
        "field in an effect, of an element": effect(Path(0, (Element(), "gone")),
                                                    Ref(list_of(OBJECT))),
        "field in an effect, of what is not known": effect(
            Path(0, (Element(), "n")), Ref(ClassType(ARRAY_LIKE, (OBJECT, OBJECT)))),
        "field in an effect, of a field": effect(Path(0, ("n", "n")), Ref(OBJECT)),
        "field in an effect, of a number": effect(Path(0, ("n",))),
        "field in an effect, of the result": effect(Path(Result(), ("n",))),
        "field in an effect, of a global": replace(effect(Path(G, ("n",))),
                                                   globals=(GlobalDecl(G, I32),)),
        "field in an effect on any object": effect(AnyPath(P, "gone")),
        "written": effects(writes=frozenset({(Path(9), Change.RESIZES)})),
        "holder": effects(keeps=frozenset({(Path(9), Path(0))})),
        "kept": effects(keeps=frozenset({(Path(0), Path(9))})),
        "what the result refers to": effects(result_from=frozenset({Path(9)})),
        "type parameter that a copy depends on": change_class(LIST, copyable=("U",)),
    },
    "declaration": {
        "no parameters at all": method(),
        "object as self, borrowed receiver": method(ParamDecl("self", OBJECT)),
        "reference as self, owned receiver": method(replace(ME, owned=True)),
        "constructor that is given the object": method(
            ParamDecl("self", OBJECT, owned=True), kind=FunctionKind.INIT),
        "constructor of a value": with_builtins(method(
            ParamDecl("self", BigInt()), kind=FunctionKind.INIT, owner="Whole"), Whole=BigInt()),
        "class that is said to be a built-in type": with_builtins(program(), Whole=OBJECT),
        "None as a built-in type": with_builtins(program(), Whole=UNIT),
        "constructor for some type arguments": with_functions(
            with_body(), FunctionDecl(FuncId("builtins", "list", "__init__", 9),
                                      (ParamDecl("self", Ref(list_of(I32))), ParamDecl("n", I32)),
                                      UNIT, None, FunctionKind.INIT, params("T"),
                                      may_interrupt=False)),
        "constructor of a number": method(ParamDecl("self", Ref(I32)),
                                          kind=FunctionKind.INIT),
        "constructors of two types": with_functions(with_builtins(
            value(num(1)), Whole=BigInt()), *(FunctionDecl(FuncId("main", "Whole", "__init__", n),
                                          (ParamDecl("self", Ref(t, readonly=True)),
                                           ParamDecl("n", I32)), UNIT, None, FunctionKind.INIT,
                                                           may_interrupt=False)
                             for n, t in enumerate((BigInt(), STR)))),
        "method on an object of another class": method(ParamDecl("self", Ref(ClassType(R)))),
        "constructor of another class": method(ParamDecl("self", Ref(ClassType(R))),
                                               kind=FunctionKind.INIT),
        "constructor with a result": method(ME, kind=FunctionKind.INIT, result=I32),
        "object that is not said to be taken over": plain(
            "g", params=(ParamDecl("p", OBJECT),)),
        "reference that is taken over": plain(
            "g",
            params=(ParamDecl("p", Ref(OBJECT), owned=True),)),
        "T that is lent and taken over": plain(
            "g", type_params=params("T"),
            params=(ParamDecl("p", Borrowed(T), owned=True),)),
        "overload before the first": declared(func_id(FuncId("main", None, "g", -1))),
        "bound that is a reference": plain("g", type_params=params(I=Ref(OBJECT))),
        "bound that is lent": plain("g", type_params=params("T", I=Borrowed(T))),
        "bound of a number": plain("g", type_params=(
            TypeParam("N", ParamKind.NUMBER, ClassType(EQUATABLE)),)),
        "bound that is the parameter": plain("g", type_params=params(I=TypeVar("I"))),
        "protocol that extends a class": program(protocols=(
            ProtocolDecl(WALKED, (), (OBJECT,)),)),
        "protocol that extends itself": program(protocols=(
            ProtocolDecl(WALKED, (), (ClassType(WALKED),)),)),
        "protocol's function with a body": asked("again", UNIT, body=()),
        "protocol's function that is native": asked("again", UNIT, body=NativeFunction()),
        "protocol's function without self": with_functions(with_body(), replace(
            asked_function("again", UNIT), params=())),
        "protocol's function on something else": with_functions(with_body(), replace(
            asked_function("again", UNIT), params=(ME,))),
        "index that is a text": effect(Path(0, (Element(Argument(0)),)), STR),
        "code of a module with parameters": coded(AREA.id),
        "code of a module that is a method": coded(P_INIT.id),
        "code of another module": replace(program(CODE), modules=(
            *program().modules, Module("m", CODE.id))),
        "code of a module with a result": with_functions(
            coded(CODE.id), replace(CODE, result=I32)),
        "code of a module with type parameters": with_functions(
            coded(CODE.id), replace(CODE, type_params=params("T"))),
        "Array of one type parameter": program(
            main(ExprStmt(Construct(ClassType(ClassId("main", "A"), (I32,)), ()))),
            classes=(ClassDecl(ClassId("main", "A"), params("T"), NativeClass(fixed_array=True)),)),
        "like a number": program(
            classes=(ClassDecl(ClassId("main", "A"), (), NativeClass(like=I32)),)),
        "constructor with another name": method(ME, kind=FunctionKind.INIT, name="make"),
        "locals without a body": plain("g", body=None, locals=(LocalDecl("y", I32),)),
        **{f"Array of {what}": program(classes=(ClassDecl(
            ClassId("main", "A"), ps, NativeClass(fixed_array=True)),))
           for what, ps in (("two types", params("T", "U")),
                            ("a length and a type", params(N="number", T="any")))},
        "constructor of no class": method(ME, kind=FunctionKind.INIT, owner=None),
        "method of no class": method(ME, owner=None),
    },
    "type": {
        "width of an Int": plain("g", result=FixedInt(0)),
        "width of a Float": plain("g", result=Float(16)),
        "width of a built-in type": with_builtins(program(), Whole=FixedInt(7)),
        "width in an operation": value(op("add", *[num(1, FixedInt(7))] * 2, type=FixedInt(7))),
        "width of a conversion": value(Convert(num(1), FixedInt(7))),
        **{f"{what} that is lent either way": plain("g", body=None, params=(
            ParamDecl("n", Borrowed(t)),))
           for what, t in (("number", I32), ("object", OBJECT), ("reference", Ref(OBJECT)))},
        "width in a value": value(Literal(1, FixedInt(-1))),
        "length as a result": plain("g", type_params=params(T="number"), result=T),
        "length that is lent": plain("g", type_params=params(T="number"), body=None,
                                     params=(ParamDecl("n", Borrowed(T)),)),
    },
    "type arguments": {
        "call": value(call(LIST_APPEND, XS, num(1))),
        "class": plain("g", result=ClassType(LIST)),
        "bound": plain("g", type_params=params(I=ClassType(ITERABLE))),
        "protocol above another": program(protocols=(
            ProtocolDecl(WALKED, (), (ClassType(ITERABLE),)),)),
        **{f"{what} as a length": with_functions(value(
            call(SIZED.id, types=(a,), gives=Ref(array_of(I32, 0)))), SIZED)
           for what, a in (("negative number", -1), ("type", STR), ("bool", True))},
        **{f"{what} as the length of an Array": plain("g", result=ClassType(ARRAY, (I32, a)))
           for what, a in (("negative number", -1), ("type", STR), ("bool", True))},
        "number for a type": value(call(HELD.id, types=(42,), gives=Ref(OBJECT))),
        "number for the type of a class": plain("g", result=list_of(42)),  # type: ignore[arg-type]
        "T as a length": plain("g", type_params=params("T"), result=ClassType(ARRAY, (I32, T))),
        "length as a type": plain("g", type_params=params(T="number"), result=list_of(T)),
        **{f"{what} for a value type": with_functions(with_body(), replace(
            func("g", body=None), result=ClassType(CELL, (a,)), type_params=params("U", T=kind)))
           for what, a, kind in (
               ("object", OBJECT, "any"), ("any T", T, "any"), ("T of objects", T, "object"),
               ("reference", Ref(I32), "any"), ("lent T", Borrowed(T), "value"))},
        **{f"{what} for a class of objects": with_functions(with_body(), replace(
            func("g", body=None), result=ClassType(BOX, (a,)), type_params=params("U", T=kind)))
           for what, a, kind in (
               ("number", I32, "any"), ("value class", ClassType(POINT), "any"),
               ("any T", T, "any"), ("T of values", T, "value"),
               ("reference to a number", Ref(I32), "any"), ("lent any T", Borrowed(T), "any"))},
        "of iter": walking("x", replace(over(XS, I32), iter_args=())),
        "of next": walking("x", replace(over(XS, I32), next_args=(I32, I32))),
    },
    "argument count": {
        "too few": value(call(USE.id)),
        "too many": value(call(USE.id, text("a"), num(1))),
        "self given to a new object": value(call(P_INIT.id, borrow("p"), num(1), new=True)),
    },
    "argument type": {
        "function": value(call(USE.id, num(1))),
        "at its type argument": value(call(LIST_APPEND, XS, text("a"), types=(I32,))),
        "readonly given where it may change": value(call(TAKE.id, read("ro"))),
        "borrowed through a readonly one": value(call(TAKE.id, Borrow(Pointee(read("ro"))))),
    },
    "store": {
        "local": store("x", text("a")),
        "field": with_body(Store(through("q", "n"), text("a"))),
        "from a chosen object": store("s", Read(Field(Pointee(
            Choose(TRUE, read("q"), borrow("p"))), "n"))),
        "from an object of a Block": store("s", Read(Field(Pointee(Block((), read("q"))), "n"))),
        "no conversion by itself": store("big", num(1)),
        "a view into a text": store("s", read("v")),
    },
    "final": {
        "in another function": final_global(main(SET_G)),
        "through a reference": final_global(main(Store(Pointee(Borrow(G)), num(1)))),
        "moved out": final_global(main(ExprStmt(Move(G)))),
        "moved out through a reference": final_global(main(ExprStmt(Move(Pointee(Borrow(G)))))),
        "in the code of another module": replace(
            p := final_global(func_id(OTHER_CODE, SET_G)),
            modules=(*p.modules, Module("other", OTHER_CODE))),
        "twice": final_global(replace(CODE, body=(SET_G, SET_G))),
        "on both sides of an if": final_global(
            replace(CODE, body=(If(TRUE, (SET_G,), (SET_G,)),))),
        "in a while": final_global(replace(CODE, body=(While(TRUE, (SET_G,)),))),
        "in the condition of a while": final_global(replace(CODE, body=(
            While(Block((SET_G,), TRUE), ()),))),
        "in a for": final_global(replace(CODE, body=(
            ForEach(Local("x"), Count(num(0), num(1), num(1)), (SET_G,)),), locals=(
                LocalDecl("x", I32),))),
        "in a Block in a loop": final_global(replace(CODE, body=(
            While(TRUE, (ExprStmt(Block((SET_G,), num(1))),)),))),
        "a variable of a class, which has its value": replace(
            with_functions(coded(CODE.id), replace(CODE, body=(Store(COUNT, num(1)),))),
            globals=(GlobalDecl(COUNT, I32, final=True, value=num(1)),)),
    },
    "result": {
        "type": with_body(Return(text("a")), result=I32),
        "none": with_body(Return(), result=I32),
        "one too many": with_body(Return(num(1))),
    },
    "condition": {
        "if": with_body(If(num(1), ())),
        "while": with_body(While(num(1), ())),
        "and": value(Logic(LogicOp.AND, TRUE, num(1))),
        "or": value(Logic(LogicOp.OR, num(1), TRUE)),
        "choose": value(Choose(num(1), num(1), num(2))),
    },
    "reference": {
        "Ref for a value": value(call(KEEP.id, read("q"))),
        "value for a Ref": value(call(TAKE.id, Move(Local("p")))),
        "stored": store("p", read("q")),
        "else": with_body(If(TRUE, (), (Store(Local("p"), read("q")),))),
        "body of a loop": with_body(ForEach(Local("x"), Count(num(0), num(1), num(1)),
                                            (Store(Local("p"), read("q")),))),
        "copied": value(Copy(Move(Local("p")))),
        "walked and given away": walking("x", over(Move(Local("xs")), I32)),
        "walked by who takes it over, only lent": walking("x", over(XS, I32, LIST_ITER_OWNED)),
    },
    "pointee": {"of a number": value(Read(Pointee(read("x"))))},
    "read": {
        "local": store("p", read("p")),
        "list": store("xs", read("xs")),
        "through a Ref": store("p", Read(Pointee(read("q")))),
        "value that has one owner": with_body(ExprStmt(read("lock")),
                                              more=(LocalDecl("lock", ClassType(LOCK)),)),
        "T, which may be an object": generic(read("a")),
        "element that has one owner": with_body(ExprStmt(Read(Pointee(
            call(LIST_GET, borrow("locks"), num(0), types=(ClassType(LOCK),),
                 gives=Ref(ClassType(LOCK)))))), more=(
                     LocalDecl("locks", list_of(ClassType(LOCK))),)),
        "T that stands for objects": generic(read("a"), "object"),
    },
    "copy": {
        "of a number": value(Copy(num(1))),
        "of a borrowed number": value(Copy(borrow("x"))),
        "of a class that is not copyable": value(Copy(read("z"))),
        "of a class with a __copy__": value(Copy(borrow("own"))),
        "of a list of what cannot be copied": value(Copy(borrow("zs"))),
        "of lists of it": value(Copy(Borrow(Pointee(call(
            HELD.id, types=(list_of(list_of(ClassType(FROZEN))),)))))),
        "of a T that stands for values": generic(Copy(Borrow(Local("a"))), "value"),
        "of what holds it by its T": value(Copy(call(HELD.id, types=(
            ClassType(HOLDER, (ClassType(FROZEN),)),)))),
    },
    "elements": {
        "too few": value(Construct(array_of(I32, 2), (num(1),))),
        "too many": value(Construct(array_of(I32, 1), (num(1), num(2)))),
        "type": value(Construct(array_of(I32, 1), (text("a"),))),
        "fields": value(Construct(OBJECT, ())),
        "type of a field": value(Construct(OBJECT, (text("a"),))),
        "class of the library": value(Construct(list_of(I32), ())),
        "number": value(Construct(I32, ())),
        "protocol": value(Construct(iterator_of(I32), ())),
    },
    "literal": {
        "too large": value(Literal(128, FixedInt(8))),
        "far too large": value(Literal(1000, FixedInt(8))),
        "number as a character": value(Literal(1, Char())),
        "too small": value(Literal(-1, FixedInt(8, signed=False))),
        "text as a number": value(Literal("1", I32)),
        "too large for the field": start(I32, num(2**40)),
        "number as a bool": value(Literal(1, Bool())),
        "bool as a number": value(Literal(True, I32)),
        "whole number as a float": value(Literal(1, Float())),
        "too large without a sign": value(Literal(256, FixedInt(8, signed=False))),
        "two characters": value(Literal("ab", Char())),
        "character that is not ASCII": value(Literal("\u017c", Char())),
        "too large for a short float": value(Literal(1e39, Float(32))),
        "too exact for a short float": value(Literal(0.1, Float(32))),
        "text as a view of one": value(Literal("ab", ClassType(VIEW))),
        "bytes as a buffer": value(Literal(b"ab", ClassType(BUFFER))),
        "text as bytes": value(Literal("ab", Bytes())),
    },
    "start value": {
        "of another type than the field": start(I32, Literal(3, FixedInt(64))),
        "a text for a number": start(I32, text("3")),
        "of another type than a class variable": variable(COUNT, Literal(3, FixedInt(64))),
        "a class variable that has none": variable(COUNT, None),
        "a name of a module": variable(G, num(3)),
        "a name that the output provides": replace(program(), globals=(GlobalDecl(
            G, I32, True, {"cpp": Binding(BindingKind.TEMPLATE, "x")}, num(3)),)),
        "a call": start(I32, call(AREA.id, num(1), num(2))),
        "a call for a parameter": parameter(call(AREA.id, num(1), num(2))),
        "a local": variable(COUNT, read("x")),
        "a block": variable(COUNT, Block((), num(1))),
        "a sum of another type": variable(COUNT, op("add", *[num(1, FixedInt(64))] * 2,
                                                    type=FixedInt(64))),
        "a variable that the code of the module stores": variable(
            COUNT, Read(G), GlobalDecl(G, I32)),
        "a field that reads what may have changed": replace(
            start(I32, Read(COUNT)), globals=(GlobalDecl(COUNT, I32, value=num(1)),)),
        "a parameter that reads what may have changed": parameter(
            Read(COUNT), GlobalDecl(COUNT, I32, value=num(1))),
        "itself": variable(COUNT, op("add", Read(COUNT), num(1))),
    },
    "conversion": {
        "conversion of a text": to(I32, text("1")),
        "a number turned into a bool": to(BOOL, num(1)),
        "a float turned into a bool": to(BOOL, Literal(0.5, Float())),
        "conversion of a reference to its own type": value(Convert(read("q"), Ref(OBJECT))),
        "conversion of nothing": value(Convert(Literal(None, UNIT), UNIT)),
        "conversion to a text": to(STR, num(1)),
        "conversion of an object": to(STR, borrow("p")),
        "conversion to an object": to(OBJECT, text("a")),
        "conversion giving a reference": to(Ref(ClassType(TEXT)), text("a")),
        "conversion of a borrowed number": to(BigInt(), borrow("x")),
        "conversion of a borrowed text": to(ClassType(VIEW), borrow("s")),
        **{f"{what} turned into a character": to(Char(), v) for what, v in (
            ("a text", read("s")), ("a view", read("v")), ("a text object", borrow("t")))},
        "bytes turned into a text": to(STR, read("raw")),
        "a buffer turned into a text": to(ClassType(TEXT), borrow("buf")),
        "a text turned into bytes": to(Bytes(), text("a")),
        "a text turned into a buffer": to(ClassType(BUFFER), text("a")),
        "a character turned into bytes": to(Bytes(), Literal("a", Char())),
        "range of a longer float": to_checked(Float(32), FLOATS[0]),
        "range of a number of fixed size as a float": to_checked(Float(), num(1)),
        "range of a text": to_checked(STR, read("v")),
    },
    "operation": {
        "operands": value(op("add", num(1))),
        "texts": value(op("add", text("a"), text("b"), type=STR)),
        "numbers of two types added": value(op("add", num(1), num(1, FixedInt(64)))),
        "a sum of another type than its numbers": value(
            op("add", num(1), num(1), type=FixedInt(64))),
        "a whole number and a float divided": value(
            op("truediv", num(1), Literal(1.0, Float()), type=Float())),
        "whole numbers of two types divided": value(
            op("truediv", num(1), num(1, FixedInt(64)), type=Float())),
        "floats divided, giving a shorter one": value(
            op("truediv", *FLOATS, type=Float(32))),
        "whole numbers divided, giving a shorter one": value(
            op("truediv", num(1), num(3), type=Float(32))),
        "bools divided": value(op("truediv", TRUE, TRUE, type=Float())),
        "a whole quotient": value(op("truediv", num(1), num(1))),
        "a negation of another type": value(op("neg", num(1), type=FixedInt(8))),
        "texts compared": value(op("eq", text("a"), text("b"), type=BOOL)),
        "two number types compared": value(op("lt", num(1), Literal(1, FixedInt(64)), type=BOOL)),
        "a bool and a number compared": value(op("eq", lit(True, BOOL), num(1), type=BOOL)),
        "texts ordered": value(op("lt", text("a"), text("b"), type=BOOL)),
        "a character and a number compared": value(op("eq", lit("a", Char()), num(1), type=BOOL)),
        "a number and a character compared": value(op("eq", num(1), lit("a", Char()), type=BOOL)),
        "characters compared, giving a number": value(op("lt", *[lit("a", Char())] * 2)),
        "characters added": value(op("add", *[lit("a", Char())] * 2)),
        "result": value(op("lt", num(1), num(2), type=I32)),
        **{f"{name} giving a {type(t).__name__}": value(op(name, *[num(1)] * n, type=t))
           for name, n in (("bitand", 2), ("shl", 2), ("invert", 1)) for t in (Float(), BOOL)},
        "check it cannot have": value(op("lt", num(1), num(2), type=BOOL, checks=("overflow",))),
        "texts divided": value(op("truediv", text("a"), text("b"), type=Float())),
        "result of not": value(op("not", TRUE, type=I32)),
        "count of a shift": value(op("shl", num(1), FLOATS[0])),
        "a number and a text compared": value(op("lt", num(1), text("a"))),
        "a text and a number compared": value(op("lt", text("a"), num(1))),
        "zero division of a sum": value(op("add", num(1), num(1), checks=("zero_division",))),
        "range of a sum": value(op("add", num(1), num(1), checks=("range",))),
        "overflow of bits": value(op("bitand", num(1), num(1), checks=("overflow",))),
        "overflow of a remainder": value(op("mod", num(1), num(1), checks=("overflow",))),
        "range of a power of floats": value(op("pow", *FLOATS, type=Float(), checks=("range",))),
        "overflow of a big int": value(op("add", *[num(1, BigInt())] * 2, type=BigInt(),
                                          checks=("overflow",))),
        "overflow of a float": value(op("mul", *FLOATS, type=Float(), checks=("overflow",))),
        "not of a number": value(op("not", num(1), type=BOOL)),
        "shift of a float": value(op("shl", Literal(1.0, Float()), num(2), type=Float())),
        "invert of a float": value(op("invert", Literal(1.0, Float()), type=Float())),
        "bits of a float": value(op("bitand", *FLOATS, type=Float())),
        "sum of bools": value(op("add", TRUE, TRUE, type=BOOL)),
        "negated bool": value(op("neg", TRUE, type=BOOL)),
    },
    "choose": {
        "two types": value(Choose(TRUE, num(1), text("a"))),
        "references to two classes": value(Choose(TRUE, read("q"), read("z"))),
    },
    "new": {"function": value(call(AREA.id, num(1), num(2), new=True))},
    "end": {
        "a function without self": ending(end(kind=FunctionKind.FUNCTION)),
        "a second parameter": ending(end(params=(*END.params, ParamDecl("n", I32)))),
        "one that takes its object over": ending(end(params=(
            ParamDecl("self", ClassType(ENDS), owned=True),))),
        "one that gives something": ending(end(result=I32, body=None)),
        "two of them": ending(END, end(id=replace(END.id, overload=1))),
        "a call of it": ending(END, func("g", ("e", Ref(ClassType(ENDS))), body=(
            ExprStmt(call(END.id, read("e"), gives=UNIT)),))),
        "a class that can be copied": ending(END, copyable=()),
        "a class with such an object in it": ending(END, around=()),
        "a class of values": ending(END, value=True),
    },
    "readonly": {
        "field": with_body(Store(through("ro", "n"), num(1))),
        "object": with_body(Store(Pointee(read("ro")), call(P_INIT.id, num(1), new=True))),
        "of a chosen object": with_body(Store(Field(Pointee(
            Choose(TRUE, read("q"), read("ro"))), "n"), num(1))),
        "of an object that is lent readonly": with_functions(with_body(Store(Field(Pointee(
            call(FIRST.id, read("rops"), types=(OBJECT,))), "n"), num(1))), FIRST),
        "moved": store("p", Move(Pointee(read("ro")))),
        "field that is a reference": with_body(
            Store(through("roh", "other"), read("z")), more=(ROH,)),
        "object behind a field": with_body(
            Store(Pointee(Read(through("roh", "other"))), Move(Local("fz"))),
            more=(ROH, LocalDecl("fz", ClassType(FROZEN)))),
        "initialized again": value(call(P_INIT_RO.id, read("ro"))),
        "given for a protocol that wants its elements": made_from(
            Ref(list_of(OBJECT), True), OBJECT, Elements.COPIED),
        "of an element of a readonly list": with_body(
            ForEach(Local("r"), over(read("rops"), Ref(OBJECT, readonly=True), item=OBJECT), (
                Store(through("r", "n"), num(1)),)), more=(LocalDecl(
                    "r", Ref(OBJECT, readonly=True)),)),
    },
    "walk": {
        "count of another type": walking("x", Count(num(0), num(1, BigInt()), num(1))),
        "step that is a text": with_body(
            ForEach(Local("x"), Count(num(0), num(1), read("s")), ())),
        "count of floats": with_body(ForEach(Local("f"), Count(*FLOATS, FLOATS[0]), ()),
                                     more=(LocalDecl("f", Float()),)),
        "iter of another name": walking("x", over(XS, I32, LIST_GET)),
        "iter called something else": stepping("each"),
        "iter of no class": stepping(owner=None, kind=FunctionKind.FUNCTION),
        "iter that takes more": stepping(more=(ParamDecl("n", I32),)),
        "next of another name": walking("x", over(XS, I32, next=LIST_ITER)),
        "container of another class": walking("x", over(borrow("arr"), I32)),
        "no container": walking("x", over(borrow("p"), I32)),
        "list of something else": walking("s", over(XS, STR)),
        "readonly container, iter that may change it": stepping(over_=read("roxs")),
        "next of other values": walking("s", replace(over(XS, I32), next_args=(STR,),
                                                     element=STR)),
        "element": walking("s", replace(over(XS, I32), element=STR)),
        "element that may be changed, of a readonly container": walking(
            "q", over(read("rops"), Ref(OBJECT))),
        "number that is borrowed": walking("x", replace(over(XS, I32), use=Use.BORROWS)),
        "number that is copied": walking("x", replace(over(XS, I32), use=Use.COPIES)),
        "number, reference as target": walking("q", over(XS, I32)),
        "reference that is taken": walking(
            "q", over(borrow("ps"), Ref(OBJECT), use=Use.TAKES)),
        "element with something readonly inside": with_body(
            ForEach(Local("m"), replace(over(borrow("lists"), Ref(list_of(Ref(OBJECT)))),
                                 element=Ref(list_of(Ref(OBJECT, True)))), ()),
            more=(LocalDecl("lists", list_of(list_of(Ref(OBJECT)))),
                  LocalDecl("m", Ref(list_of(Ref(OBJECT, True)))))),
        "direct over what is its own iterator": with_functions(
            walking("x", replace(over(borrow("t"), I32, COUNTING[0].id, next=COUNTING[1].id,
                                      direct=True), iter_args=(), next_args=())), *COUNTING),
        "direct, by an iter with a body": with_functions(
            walking("x", replace(over(borrow("t"), I32, COUNTING[0].id, direct=True),
                                 iter_args=())),
            replace(COUNTING[0], result=iterator_of(I32), body=(While(TRUE, ()),))),
        "readonly iterator, next that changes it": with_functions(
            walking("x", replace(over(borrow("t"), I32, COUNTING[0].id, next=COUNTING[1].id),
                                 iter_args=(), next_args=())),
            replace(COUNTING[0], result=Ref(ClassType(TEXT), True)), COUNTING[1]),
        "lent object that is taken": walking("p", over(borrow("ps"), OBJECT, use=Use.TAKES)),
        "lent object that is copied into a reference": walking(
            "q", replace(over(borrow("ps"), Ref(OBJECT)), use=Use.COPIES)),
        "lent object that is borrowed as an object": walking(
            "p", over(borrow("ps"), OBJECT, use=Use.BORROWS)),
        "new object that is borrowed": walking("q", replace(
            over(Move(Local("ps")), OBJECT, LIST_ITER_OWNED), use=Use.BORROWS)),
        "reference to another class": walking("z", over(borrow("ps"), Ref(OBJECT))),
        "readonly element, target that may change it": walking(
            "q", over(borrow("ps"), Ref(OBJECT, readonly=True))),
        "element that cannot be copied": with_body(
            ForEach(Local("n"), over(borrow("zs"), ClassType(FROZEN), use=Use.COPIES), ()),
            more=(LocalDecl("n", ClassType(FROZEN)),)),
        "value that cannot be copied": with_body(
            ForEach(Local("n"), over(borrow("locks"), ClassType(LOCK), use=Use.COPIES), ()),
            more=(LocalDecl("n", ClassType(LOCK)), LocalDecl("locks", list_of(ClassType(LOCK))))),
        "element with a __copy__": with_body(
            ForEach(Local("own"), over(borrow("owns"), ClassType(OWN), use=Use.COPIES), ()),
            more=(LocalDecl("owns", list_of(ClassType(OWN))),)),
    },
    "jump": {
        "break": with_body(Break()),
        "continue": with_body(If(TRUE, (Continue(),))),
        "break out of a Block": with_body(While(TRUE, (ExprStmt(Block((Break(),), num(1))),))),
        "return out of a Block": value(Block((Return(),), num(1))),
        "break after a loop": with_body(LOOP, Break()),
        "break after a loop of numbers": with_body(
            ForEach(Local("x"), Count(num(0), num(1), num(1)), ()), Break()),
        "break after a Block, in no loop": with_body(ExprStmt(Block((), num(1))), Break()),
    },
    "hidden": {
        "never": with_body(more=(HIDDEN,)),
        "twice": with_body(*[Store(Local("_h"), num(1))] * 2, more=(HIDDEN,)),
        "in a loop's head and its body": with_body(
            ForEach(Local("_h"), Count(num(0), num(1), num(1)), (Store(Local("_h"), num(1)),)),
            more=(HIDDEN,)),
        "flag that is never set": with_body(more=(FLAG,)),
        "flag that is a number": with_body(Store(Local("_h"), num(1)), Store(Local("_h"), num(2)),
                                           more=(replace(HIDDEN, kind=LocalKind.FLAG),)),
    },
    "numbers": {
        "negative": with_body(ExprStmt(replace(num(1), number=-1), number=0)),
        "line in a declaration": plain("g", body=None, lines={0: 1}),
        "twice": program(replace(NUMBERED, body=(_IF, replace(_RETURN, number=0)))),
        "missing": program(replace(NUMBERED, body=(_IF, replace(_RETURN, number=None)))),
        "line of nothing": program(replace(NUMBERED, lines={99: 1})),
    },
    "call": {
        "another type": value(call(AREA.id, num(1), num(2), gives=STR)),
        "reference to another class": giving(
            call(SAME.id, read("q"), gives=Ref(ClassType(FROZEN)))),
        "object where one is lent": giving(call(SAME.id, read("q"), gives=OBJECT)),
        "another object made": value(call(P_INIT.id, num(1), new=True, gives=ClassType(FROZEN))),
        "made for another T": value(call(LIST_NEW, types=(I32,), new=True, gives=list_of(STR))),
        "made as a reference": value(call(P_INIT.id, num(1), new=True, gives=Ref(OBJECT))),
        "readonly lost": with_functions(value(
            call(FIRST.id, read("rops"), types=(OBJECT,), gives=Ref(OBJECT))), FIRST),
        "readonly inside": value(call(
            HELD.id, types=(list_of(Ref(OBJECT)),), gives=Ref(list_of(Ref(OBJECT, True))))),
        "readonly inside what is made": value(call(
            LIST_NEW, types=(Ref(OBJECT),), new=True, gives=list_of(Ref(OBJECT, True)))),
        "readonly lost, by a reference as T": giving(call(
            SAME_T.id, read("ro"), types=(Ref(OBJECT, True),), gives=Ref(OBJECT))),
        **{f"from {what}": with_functions(
            with_body(ExprStmt(call(f.id, (Read if isinstance(t, Ref) else Move)(Local("a")))),
                      more=(LocalDecl("a", t),)), f)
           for what, f, t in (
               ("a field that is readonly", LEAK, Ref(ClassType(SHOWN))),
               ("a field of something readonly", LEAK_ONE, Ref(ClassType(HOLDER, (I32,)), True)),
               ("an element that is readonly", LEAK_FIRST, Ref(list_of(Ref(OBJECT, True)))))},
        "readonly lost inside": value(call(HELD.id, types=(Ref(OBJECT, readonly=True),),
                                           gives=Ref(Ref(OBJECT)))),
        "from something readonly": giving(call(SAME_T.id, read("ro"), types=(OBJECT,))),
    },
    "handed over": {
        "elements of a lent list": made_from(Ref(list_of(OBJECT)), OBJECT, None),
        "elements of a list that is given away": made_from(list_of(OBJECT), OBJECT, None),
        "elements nobody wants": value(call(TAKE.id, read("q"), elements=Elements.COPIED)),
        "elements of no argument": value(replace(
            call(LIST_NEW, types=(I32,), new=True), elements=((0, Elements.COPIED),))),
        "said twice": value(replace(call(LIST_FROM, XS, types=(I32, Ref(list_of(I32))), new=True),
                                    elements=((0, Elements.COPIED), (0, Elements.NOTHING)))),
    },
    "order": {
        "that of the parameters": in_order(0, 1),
        "one argument twice": in_order(1, 1),
        "one left out": in_order(1),
        "none at all": in_order(),
        "one that is not there": in_order(2, 0),
        "of nothing": value(replace(call(LIST_NEW, types=(I32,), new=True), order=())),
    },
}


@pytest.mark.parametrize("name", SAMPLES)
def test_sample_passes(name: str) -> None:
    p = sample(name)
    assert check(p) == ()
    assert check(replace(p, functions=tuple(number(f) for f in p.functions))) == ()


def test_every_rule_has_a_program_that_breaks_it() -> None:
    assert BROKEN.keys() == RULES.keys()


@pytest.mark.parametrize("rule, name", [(r, n) for r, ns in BROKEN.items() for n in ns])
def test_breaks_only_this_rule(rule: str, name: str) -> None:
    problems = check(BROKEN[rule][name])
    assert [p.rule for p in problems] == [rule], problems


ALLOWED = {
    "a field that starts with a constant": start(STR, text("a")),
    "arguments in another order than the parameters": in_order(1, 0),
    "a __del__": ending(END),
    "a __del__ of a class with a __copy__": ending(END, end(
        id=replace(END.id, name="__copy__"), result=ClassType(ENDS), body=None),
        copyable=(), around=()),
    "a __del__ that only reads its object": ending(end(params=(
        ParamDecl("self", Ref(ClassType(ENDS), readonly=True)),))),
    "a function with the name of a __del__": plain(
        "g", id=FuncId("main", None, "__del__"), result=I32, body=None),
    "a reference where a readonly one is due": store("ro", read("q")),
    "a constructor called on an object": value(call(P_INIT.id, borrow("p"), num(1))),
    "a list taken over by its copy": store("xs", Copy(XS)),
    "a constructor with a readonly self": method(ParamDecl("self", Ref(OBJECT, True)),
                                                 kind=FunctionKind.INIT),
    "constructors of a built-in type": with_functions(
        with_builtins(store("big", call(FuncId("main", "Whole", "__init__"),
                                        num(1), new=True, gives=BigInt())), Whole=BigInt()),
        *(FunctionDecl(FuncId("main", "Whole", "__init__", k),
                       (ParamDecl("self", Ref(BigInt(), readonly)), ParamDecl("n", I32)), UNIT,
                       None, FunctionKind.INIT,
                       may_interrupt=False) for k, readonly in enumerate((False, True)))),
    "a method for some type arguments": with_functions(
        with_body(), FunctionDecl(FuncId("builtins", "list", "total"),
                                  (ParamDecl("self", Ref(list_of(I32))),), I32, None,
                                  FunctionKind.METHOD, params("T"), may_interrupt=False)),
    "a T copied": generic(Copy(Borrow(Local("a")))),
    "a lent T copied": generic(Copy(read("b"))),
    "a T given on": generic(Move(Local("a"))),
    "the lent T that is readonly on one side": with_functions(with_body(), lent_t(
        Choose(TRUE, read("b"), read("c")))),
    "a lent T where a readonly one is due": with_functions(with_body(), lent_t(read("b"))),
    "code of a module": with_functions(coded(CODE.id), CODE),
    "a text that is taken over": plain("g",
                                       params=(ParamDecl("s", STR, owned=True),)),
    "a field in an effect": effect(Path(0, ("n",)), Ref(OBJECT)),
    "a field in an effect, of an element": effect(Path(0, (Element(), "n")), Ref(list_of(OBJECT))),
    "a field in an effect, of an element of an Array": effect(Path(0, (Element(), "n")),
                                                             Ref(array_of(OBJECT, 2))),
    "an element of what is not known": effect(Path(0, (Element(), Element())),
                                              Ref(ClassType(ARRAY_LIKE, (OBJECT, OBJECT)))),
    "an element of any object": effect(AnyPath(LIST, Element())),
    "a list from a list": made_from(Ref(list_of(I32)), I32),
    "a list from a T": made_from(T, I32, Elements.NOTHING),
    "a list from a list that is given away": made_from(list_of(OBJECT), OBJECT),
    "a power with a sign": value(op("pow", num(1), num(2), checks=("overflow", "range"))),
    "a float turned into a big number": to_checked(BigInt(), FLOATS[0]),
    "a big number turned into a small one": to_checked(I32, num(1, BigInt())),
    "a big number turned into a float": to_checked(Float(), num(1, BigInt())),
    "break in a loop of a Block": value(Block((While(TRUE, (Break(),)),), num(1))),
    "a hidden local read twice": with_body(
        Store(Local("_h"), num(1)), Store(Local("x"), op("add", read("_h"), read("_h"))),
        more=(HIDDEN,)),
    "a number added to a float": value(op("add", *[Literal(1.0, Float())] * 2, type=Float())),
    "a float negated": value(op("neg", Literal(1.0, Float()), type=Float())),
    "a bool turned around": value(op("not", TRUE, type=BOOL)),
    "bits turned around": value(op("invert", num(1))),
    "a number read through a readonly reference": store("x", Read(through("ro", "n"))),
    "a copy of what does not own its elements": value(Copy(Borrow(Pointee(call(
        HELD.id, types=(ClassType(SPAN, (ClassType(FROZEN),)),)))))),
    "a copy of a list of what copies itself only": replace(value(Copy(Borrow(Pointee(call(
        HELD.id, types=(list_of(ClassType(OWN)),)))))), classes=with_body().classes),
    "a readonly object for a protocol, of which it is only lent": with_functions(
        value(call(SHAPED.id, read("ro"), types=(Ref(OBJECT, True),))), SHAPED),
    "a type parameter as a bound": plain("g", type_params=params("T", I=T)),
    "a class as a bound": plain("g", type_params=params(I=OBJECT)),
    "a protocol above another": program(protocols=(
        ProtocolDecl(WALKED, params("T"), (iterable_of(T), ClassType(EQUATABLE))),)),
    "a protocol's function that gives what it is asked of": asked("again", Borrowed(SELF)),
    "a second overload": with_functions(
        value(call(replace(USE.id, overload=1), gives=UNIT)),
        func_id(replace(USE.id, overload=1))),
    "a final global": final_global(replace(CODE, body=(If(TRUE, (SET_G,)),))),
    "a final global after a loop": final_global(replace(CODE, body=(LOOP, SET_G))),
    "a variable of a class": replace(with_body(Store(COUNT, Read(COUNT))), globals=(
        GlobalDecl(COUNT, I32, value=num(1)),)),
    "a final variable of a class": replace(program(), globals=(
        GlobalDecl(COUNT, I32, final=True, value=num(1)),)),
    "a field of what a final global holds": replace(
        with_body(Store(Field(G, "n"), num(1))), globals=(GlobalDecl(G, OBJECT, final=True),)),
    "a global that is stored anywhere": replace(
        with_body(SET_G, SET_G), globals=(GlobalDecl(G, I32),)),
    "a global": replace(value(Read(G)), globals=(GlobalDecl(G, I32),)),
    "a class variable of the output": replace(value(Read(COUNT)), globals=(
        GlobalDecl(COUNT, I32, bindings={"cpp": Binding(BindingKind.TEMPLATE, "x")}),)),
    "effects on what is declared": replace(
        plain("g", body=NativeFunction(Effects(reads=frozenset({Path(G), AnyPath(P, "n")})))),
        globals=(GlobalDecl(G, I32),)),
    "an effect on the element a parameter names": with_functions(
        with_body(), FunctionDecl(FuncId("main", None, "g"), (
            ParamDecl("xs", Ref(list_of(I32))), ParamDecl("n", I32)), UNIT, NativeFunction(Effects(
                reads=frozenset({Path(0, (Element(Argument(1)),))}))), may_interrupt=False)),
    "a parameter to take over": with_functions(with_body(), FunctionDecl(
        FuncId("main", None, "g"), (ParamDecl("a", STR),), STR, NativeFunction(
            adopts=frozenset({0})), may_interrupt=False)),
    "a value type as self": with_builtins(method(ParamDecl("self", STR), owner="Text2"),
                                          Text2=STR),
    "every built-in type": replace(program(classes=VIEWS), builtins=BUILTINS),
    "a class like a str that is no view of one": program(classes=(*VIEWS, ClassDecl(
        ClassId("main", "Text"), (), NativeClass(like=STR)))),
    "a method of a nested class": program(
        FunctionDecl(FuncId("main", "Out.In", "f"), (ParamDecl(
            "self", Ref(ClassType(ClassId("main", "Out.In")))),), UNIT, (), FunctionKind.METHOD,
                     may_interrupt=False),
        classes=(ClassDecl(ClassId("main", "Out.In"), (), NativeClass()),)),
    "an object as self": method(ParamDecl("self", OBJECT, owned=True)),
    "a function of a class": method(kind=FunctionKind.FUNCTION),
    "an Array without elements": value(Construct(array_of(I32, 0), ())),
    "a flag stored twice": with_body(SET_FLAG, SET_FLAG, more=(FLAG,)),
    "a flag stored once": with_body(SET_FLAG, more=(FLAG,)),
    "a value class made and read": with_body(
        Store(Local("pt"), call(POINT_INIT.id, num(1), new=True)),
        Store(Local("x"), Read(Field(Local("pt"), "x"))), Store(Local("pt"), read("pt"))),
    "a copy of a holder of itself": value(Copy(Borrow(Pointee(call(
        HELD.id, types=(ClassType(HOLDER, (OBJECT,)),)))))),
    "a copy of a list of what copies itself": value(Copy(Borrow(Pointee(call(
        HELD.id, types=(list_of(ClassType(OWN)),)))))),
    "a reference that is readonly on one side": store("ro", Choose(TRUE, read("q"), read("ro"))),
    "a reference that is readonly on the other": store("ro", Choose(TRUE, read("ro"), read("q"))),
    "a readonly reference bound again": store("ro", read("ro")),
    "a readonly element of a list": with_functions(
        store("ro", call(FIRST.id, read("rops"), types=(OBJECT,))), FIRST),
    "a return after a Block": with_body(ExprStmt(Block((), num(1))), Return()),
    "a loop that goes over the elements itself": walking("x", over(XS, I32, direct=True)),
    "a break after a Block of a loop": with_body(
        While(TRUE, (ExprStmt(Block((LOOP,), num(1))), Break()))),
    "a break after a loop in a loop": with_body(While(TRUE, (LOOP, Break()))),
    "zero without a sign": value(Literal(0, FixedInt(8, signed=False))),
    "a hidden local that a loop stores": with_body(
        ForEach(Local("_h"), Count(num(0), num(1), num(1)), ()), more=(HIDDEN,)),
    "a float turned into a whole number": to_checked(I32, FLOATS[0]),
    "a bool turned into a number": to(I32, TRUE),
    "a number turned into a longer one": to(BigInt(), num(1)),
    **{f"a {a} turned into a {b}": to(t, v)
       for a, v in (("str", read("s")), ("view", read("v")), ("char", lit("a", Char())),
                    ("lent text object", borrow("t")),
                    ("new text object", Move(Local("t"))))
       for b, t in (("str", STR), ("view", ClassType(VIEW)), ("text object", ClassType(TEXT)))},
    "a char that stays one": to(Char(), lit("a", Char())),
    **{f"a literal {t}": value(Literal(v, t)) for v, t in (
        ("a", Char()), (b"a", Bytes()), (None, UNIT), (127, FixedInt(8)), (-128, FixedInt(8)),
        (255, FixedInt(8, signed=False)), (1 << 99, BigInt()), (1.5, Float(32)))},
    **{f"{a} turned into {b}": to(t, v)
       for a, v in (("bytes", read("raw")), ("a lent buffer", borrow("buf")),
                    ("a bytes literal", Literal(b"a", Bytes())))
       for b, t in (("bytes", Bytes()), ("a buffer", ClassType(BUFFER)))},
    "a shift by another type": store("big", op("shl", read("big"), num(3), type=BigInt())),
    "a big number shifted by a checked count": store("big", op(
        "shl", read("big"), num(3), type=BigInt(), checks=("range",))),
    "whole numbers divided": value(op("truediv", num(1), num(2), type=Float(),
                                      checks=("zero_division",))),
    "elements of an Array": store("arr", Construct(array_of(I32, 2), (num(1), num(2)))),
    "a field made ready": store("p", Construct(OBJECT, (num(1),))),
    "a T that stands for values, read": generic(read("a"), "value"),
    "a T that stands for values, lent and returned": generic(
        call(HELD_VALUE.id, types=(T,), gives=T), "value"),
    "a type parameter as a length": plain("g", type_params=params(N="number"),
                                          result=ClassType(ARRAY, (I32, TypeVar("N")))),
    "a value type for one": with_functions(with_body(), replace(
        func("g", body=None), result=ClassType(CELL, (ClassType(POINT),)))),
    "a T of values for one": with_functions(with_body(), replace(
        func("g", body=None), result=ClassType(CELL, (T,)), type_params=params(T="value"))),
    "a reference to an object for a class of objects": with_functions(with_body(), replace(
        func("g", body=None), result=ClassType(BOX, (Ref(OBJECT),)))),
    "elements of a T that are copied": with_functions(
        with_body(), FunctionDecl(FuncId("main", None, "g"), (ParamDecl("ts", Ref(list_of(T))),),
                                  UNIT, (ForEach(Local("t"), replace(
                                      over(read("ts"), T), next_args=(Borrowed(T),),
                                      element=Borrowed(T),
                              use=Use.COPIES), ()),), FunctionKind.FUNCTION, params("T"),
                                  (LocalDecl("t", T),), may_interrupt=False)),
    **{f"a list whose elements are {said.value}": made_from(Ref(list_of(OBJECT)), OBJECT, said)
       for said in Elements},
    "a list literal of objects": made_from(array_of(ClassType(FROZEN), 0), ClassType(FROZEN),
                                           literal=True),
    "a call that gives less than it could": giving(
        call(SAME.id, read("q"), gives=Ref(OBJECT, readonly=True))),
    "something readonly from something readonly": giving(
        call(SAME_T.id, read("ro"), types=(OBJECT,), gives=Ref(OBJECT, readonly=True))),
    "a value from something readonly": giving(call(SAME_T.id, num(1), types=(I32,))),
    "a value from a field that is readonly": with_functions(
        with_body(ExprStmt(call(VALUE_OF.id, read("a"))), more=(LocalDecl(
            "a", Ref(ClassType(SHOWN))),)),
        VALUE_OF),
    "a result from what is not known": with_functions(
        with_body(ExprStmt(call(ANY_OF.id, read("a"), types=(OBJECT,))),
                  more=(LocalDecl("a", Ref(ClassType(HOLDER, (OBJECT,)))),)), ANY_OF),
    "a readonly reference as T": giving(call(
        SAME_T.id, read("ro"), types=(Ref(OBJECT, True),), gives=Ref(OBJECT, True))),
    "a readonly reference as T, where T may be changed": with_functions(
        value(call(LENT.id, read("ro"), types=(Ref(OBJECT, True),))), LENT),
    "a readonly reference as T, that is kept": with_body(
        ExprStmt(call(LIST_APPEND, borrow("ros"), read("ro"), types=(Ref(OBJECT, True),))),
        more=(LocalDecl("ros", list_of(Ref(OBJECT, True))),)),
    "an object given for a protocol": with_functions(
        value(call(SHAPED.id, read("q"), types=(OBJECT,))), SHAPED),
    "a number given for a protocol": with_functions(
        value(call(SHAPED.id, num(1), types=(I32,))), SHAPED),
    "a readonly object for a protocol that only looks": with_functions(
        value(call(LOOKS.id, read("ro"), types=(OBJECT,))), LOOKS),
    "a T given for a protocol": with_functions(with_body(), SHAPED, lent_t(
        Block((ExprStmt(call(SHAPED.id, read("b"), types=(T,))),), read("c")))),
    "characters compared": value(op("eq", *[lit("a", Char())] * 2, type=BOOL)),
    "characters ordered": value(op("lt", *[lit("a", Char())] * 2, type=BOOL)),
    "a remainder by what may be zero": value(op("mod", num(1), num(2), checks=("zero_division",))),
    "a division that may be too large": value(op(
        "floordiv", num(1), num(2), checks=("overflow", "zero_division"))),
    "an index that is not checked": value(call(LIST_AT, XS, num(0), types=(I32,))),
    "a length given on": with_functions(with_body(), SIZED, FunctionDecl(
        FuncId("main", None, "g"), (), UNIT, (ExprStmt(call(SIZED.id, types=(N,))),),
        FunctionKind.FUNCTION, params(N="number"), may_interrupt=False)),
    "a lent T of objects for a class of objects": with_functions(with_body(), replace(
        func("g", body=None), result=ClassType(BOX, (Borrowed(T),)),
        type_params=params(T="object"))),
    "a constructor that is said to change nothing": value(call(P_INIT_RO.id, new=True)),
    "a readonly list walked": walking("x", over(read("roxs"), I32)),
    "a step that hands objects over": walking("p", over(Move(Local("ps")), OBJECT,
                                                        LIST_ITER_OWNED)),
    "a readonly element": walking("ro", replace(over(borrow("ps"), Ref(OBJECT)),
                                                element=Ref(OBJECT, readonly=True))),
    "an element of a readonly list": walking("ro", replace(
        over(read("rops"), Ref(OBJECT)), element=Ref(OBJECT, readonly=True))),
    "a lent element that is not changed": walking("ro", over(borrow("ps"), Ref(OBJECT))),
    "a lent element that is copied": walking("p", over(borrow("ps"), OBJECT, use=Use.COPIES)),
    "a loop that lends its elements": walking("q", over(borrow("ps"), Ref(OBJECT))),
    "an iterator that is lent": with_functions(
        with_body(ForEach(Local("x"), over(read("itr"), I32, ITER_SELF), ()),
                  more=(LocalDecl("itr", Ref(iterator_of(I32))),))),
    "a copy of a value class that is lent": with_body(
        ForEach(Local("pt"), over(borrow("pts"), ClassType(POINT)), ()),
        more=(LocalDecl("pts", list_of(ClassType(POINT))),)),
    **{f"a quotient of two {what}": value(op("truediv", v, v, type=t)) for what, v, t in (
        ("whole numbers", num(1), Float()), ("big numbers", num(1, BigInt()), Float()),
        ("floats", Literal(1.0, Float()), Float()),
        ("short floats", Literal(1.5, Float(32)), Float(32)))},
    "a bool turned into a number": to(I32, TRUE),
    "a short float next to 0.1": value(Literal(0.10000000149011612, Float(32))),
    **{f"a short float {v}": value(Literal(v, Float(32))) for v in (
        float("inf"), float("nan"), -0.0)},
}


@pytest.mark.parametrize("name", ALLOWED)
def test_allowed(name: str) -> None:
    assert check(ALLOWED[name]) == ()


def test_bounds_that_are_each_other_are_both_named() -> None:
    p = plain("g", type_params=params(A=TypeVar("B"), B=TypeVar("A")))
    assert [(x.rule, x.text) for x in check(p)] == [
        ("declaration", f"the bound of {name} leads back to itself") for name in "AB"]


def test_classes_that_contain_each_other_are_both_named() -> None:
    one, two, around = (ClassId("main", x) for x in ("One", "Two", "Around"))
    p = program(classes=(
        ClassDecl(around, (), (FieldDecl("a", ClassType(one)),)),
        ClassDecl(one, (), (FieldDecl("a", ClassType(two)),)),
        ClassDecl(two, (), (FieldDecl("a", ClassType(one)), FieldDecl("b", I32)))))
    assert [x.text for x in check(p)] == ["One contains itself", "Two contains itself"]
    # A list or a reference is no part of an object.
    p = program(classes=(ClassDecl(one, (), (
        FieldDecl("a", list_of(ClassType(one))), FieldDecl("b", Ref(ClassType(one))))),))
    assert check(p) == ()


def test_protocols_that_extend_each_other_are_both_named() -> None:
    p = program(protocols=(ProtocolDecl(WALKED, (), (ClassType(P_ABOVE),)),
                           ProtocolDecl(P_ABOVE, (), (ClassType(WALKED),))))
    assert [x.text for x in check(p)] == ["Walked extends itself", "Above extends itself"]


def test_problem_says_where() -> None:
    bad = ExprStmt(call(USE.id, num(1)))
    f = number(main(bad), lambda x: 8)
    (problem,) = check(program(f))
    assert (problem.function, problem.number, problem.line) == (f.id, 0, 8)
    assert problem.text == "s of use is i32, str is due"


def test_a_problem_of_a_type_in_a_body_says_where() -> None:
    f = number(main(ExprStmt(Convert(num(1), FixedInt(7)))), lambda x: 8)
    (problem,) = check(program(f))
    assert (problem.rule, problem.function, problem.number, problem.line) == ("type", f.id, 1, 8)


def lending(name: str, param: Type, *body: Stmt, result: Type = UNIT,
            of: tuple[TypeParam, ...] = params("T"),
            locals: tuple[LocalDecl, ...] = ()) -> FunctionDecl:
    return FunctionDecl(FuncId("main", None, name), (ParamDecl("b", param),), result, body,
                        FunctionKind.FUNCTION, of, locals, may_interrupt=False)


T_RO = Borrowed(T, readonly=True)
EATS = declare(FunctionDecl(
    FuncId("main", None, "eats"), (ParamDecl("x", TypeVar("I")),), UNIT, None,
    FunctionKind.FUNCTION, (*params("T"), *params(I=iterable_of(T))), may_interrupt=False))
J_RO = Borrowed(TypeVar("J"), readonly=True)


@pytest.mark.parametrize("rule, f", [
    ("readonly", lending("g", J_RO, ExprStmt(call(EATS.id, read("b"), types=(I32, J_RO))),
                         of=params(J=iterable_of(I32)))),
    ("call", lending("g", T_RO, ExprStmt(call(SAME_T.id, read("b"), types=(T,))))),
    ("result", lending("g", T_RO, Return(read("b")), result=Borrowed(T))),
    ("walk", lending("g", Ref(list_of(T), True), ForEach(Local("t"), replace(
        over(read("b"), T), next_args=(Borrowed(T),), element=Borrowed(T), use=Use.BORROWS), ()),
                     locals=(LocalDecl("t", Borrowed(T)),))),
], ids=["given to what may change it", "given back by a call", "returned", "walked"])
def test_a_t_that_is_lent_readonly_is_not_changed(rule: str, f: FunctionDecl) -> None:
    assert rule in {x.rule for x in check(with_functions(with_body(), EATS, SAME_T, f))}


@pytest.mark.parametrize("name", ["eq", "ne", "lt", "le", "gt", "ge"])
def test_a_comparison_gives_a_bool(name: str) -> None:
    assert check(value(op(name, num(1), num(2), type=BOOL))) == ()
    assert [x.rule for x in check(value(op(name, num(1), num(2))))] == ["operation"]


@pytest.mark.parametrize("name", ["bitand", "bitor", "bitxor", "shl", "shr"])
def test_an_operation_on_bits_gives_a_whole_number(name: str) -> None:
    assert check(value(op(name, num(1), num(2)))) == ()
    assert [x.rule for x in check(value(op(name, num(1), num(2), type=Float())))] == ["operation"]


@pytest.mark.parametrize("name, checks", [
    ("add", ("overflow",)), ("sub", ("overflow",)), ("mul", ("overflow",)),
    ("neg", ("overflow",)), ("pow", ("overflow", "range")), ("shl", ("overflow", "range")),
    ("shr", ("range",)), ("floordiv", ("overflow", "zero_division")), ("mod", ("zero_division",)),
])
def test_the_checks_an_operation_can_have(name: str, checks: tuple[str, ...]) -> None:
    args = [num(1)] * (1 if name == "neg" else 2)
    for c in ("overflow", "range", "zero_division"):
        found = [x.rule for x in check(value(op(name, *args, checks=(c,))))]
        assert found == ([] if c in checks else ["operation"]), c


@pytest.mark.parametrize("number, checks", [
    (num(1, BigInt()), ("overflow", "zero_division")), (num(1), ("zero_division",)),
    (num(1, FixedInt(64)), ("zero_division",)), (Literal(1.0, Float()), ("zero_division",)),
])
def test_only_a_quotient_without_a_limit_can_be_too_large(number: Literal,
                                                          checks: tuple[str, ...]) -> None:
    for c in ("overflow", "range", "zero_division"):
        found = [x.rule for x in check(value(
            op("truediv", number, number, type=Float(), checks=(c,))))]
        assert found == ([] if c in checks else ["operation"]), c


def test_the_names_of_outputs_and_modules_are_checked_everywhere() -> None:
    odd = {"a b": Binding(BindingKind.TYPE, "x")}
    p = program()
    for bad in (
            program(classes=(ClassDecl(ClassId("main", "A"), (), NativeClass(odd)),)),
            replace(p, globals=(GlobalDecl(G, I32, bindings=odd),)),
            program(classes=(ClassDecl(ClassId("nowhere", "A"), (), NativeClass()),)),
            replace(p, globals=(GlobalDecl(Global("nowhere", None, "g"), I32),))):
        assert [x.rule for x in check(bad)] == ["declared"]


def test_a_constructor_without_parameters_is_only_reported() -> None:
    bad = FunctionDecl(FuncId("main", "P", "__init__", 9), (), UNIT, None, FunctionKind.INIT,
                       may_interrupt=False)
    problems = check(with_functions(value(call(bad.id, gives=UNIT)), bad))
    assert "declaration" in {p.rule for p in problems}


@pytest.mark.parametrize("root", [G, None])
def test_a_result_from_something_readonly_that_is_no_parameter(root: Global | None) -> None:
    """A global that holds a readonly reference, and such a field of any object."""
    p = Path(root) if root is not None else AnyPath(SHOWN, "seen")
    gives = declare(FunctionDecl(FuncId("main", None, "gives"), (), Ref(OBJECT),
                                 NativeFunction(Effects(result_from=frozenset({p}))),
                                 may_interrupt=False))
    used = replace(with_functions(value(call(gives.id)), gives), globals=(
        GlobalDecl(G, Ref(OBJECT, readonly=True)),))
    assert [x.rule for x in check(used)] == ["call"]


def test_mistake_inside_is_reported_once() -> None:
    """Nothing is said about what stands around it and cannot be known."""
    assert [p.rule for p in check(value(Literal(1, NO_CLASS)))] == ["declared", "literal"]
    assert [p.rule for p in check(value(Convert(num(1), NO_CLASS)))] == ["declared", "conversion"]
    v = call(TAKE.id, borrow("nobody"))
    assert [p.rule for p in check(store("s", Convert(v, STR)))] == ["declared", "conversion"]
    assert [p.rule for p in check(value(Copy(borrow("nobody"))))] == ["declared"]
    assert [p.rule for p in check(value(call(AREA.id, read("nobody"), num(1))))] == ["declared"]
    gone = read("nobody")
    for v in (Choose(TRUE, gone, num(1)), Choose(gone, num(1), num(1)), op("add", gone, num(1)),
              Choose(TRUE, num(1), gone), Convert(gone, I32), Construct(OBJECT, (gone,)),
              Logic(LogicOp.AND, gone, TRUE), Read(Pointee(gone)),
              Read(Field(Pointee(gone), "n")), Block((), gone)):
        assert [p.rule for p in check(value(v))] == ["declared"]
    for s in (Store(Local("nobody"), num(1)), Store(Local("s"), gone), Return(gone), If(gone, ()),
              ForEach(Local("x"), over(borrow("nobody"), I32), ()),
              ForEach(Local("nobody"), over(XS, I32), ()),
              ForEach(Local("x"), Count(gone, num(1), num(1)), ())):
        assert [p.rule for p in check(with_body(s))] == ["declared"]


def test_a_result_from_a_parameter_that_is_not_there() -> None:
    """It is named where the function is declared; its calls are still checked."""
    for root in (-1, 1):
        wrong = replace(SAME, body=NativeFunction(
            Effects(result_from=frozenset({Path(root)}))))
        first, *more = check(with_functions(value(call(SAME.id, read("q"))), wrong))
        assert (first.rule, first.function, more) == ("declared", SAME.id, [])


def test_the_type_arguments_of_a_loop_are_declared() -> None:
    for wrong in ({"iter_args": (NO_CLASS,)}, {"next_args": (NO_CLASS,)}):
        first, *_ = check(walking("x", replace(over(XS, I32), **wrong)))
        assert (first.rule, first.text) == ("declared", "no class main::Gone")


def test_what_something_starts_with() -> None:
    """Worked out of constants; a variable also of one that changes later."""
    c, t, g = Read(COUNT), Read(TOTAL), Read(G)
    sum_ = op("add", g, num(1), checks=("overflow",))
    final = GlobalDecl(G, I32, True, value=num(1))
    for p in (variable(COUNT, sum_, final),
              variable(COUNT, t, GlobalDecl(TOTAL, I32, value=g), final),
              parameter(sum_, final), replace(start(I32, sum_), globals=(final,)),
              replace(start(BOOL, Logic(LogicOp.AND, op("lt", g, num(2), type=BOOL), TRUE)),
                      globals=(final,)),
              replace(start(FixedInt(64), Convert(c, FixedInt(64))),
                      globals=(GlobalDecl(COUNT, I32, True, value=num(1)),))):
        assert not check(p)


@pytest.mark.parametrize("does, works", [
    (Effects(True), True),
    (Effects(True, reads=frozenset({Path(0)}), fails=frozenset({Failure.CHECK})), True),
    (Effects(), False),
    (Effects(True, output=True), False),
    (Effects(True, reads=frozenset({Path(G)})), False),
    (Effects(True, writes=frozenset({(Path(0), Change.REPLACES)})), False),
])
def test_a_native_function_in_a_start_value(does: Effects, works: bool) -> None:
    """It only makes a value of what it is given, else it is something that has to run."""
    fn = declare(FunctionDecl(FuncId("main", None, "made"), (ParamDecl("a", STR),), I32,
                              NativeFunction(does), may_interrupt=False))
    p = with_functions(variable(COUNT, call(fn.id, text("a"))), fn)
    found = [x for x in check(p) if x.rule == "start value"]
    assert [x.text for x in found] == ([] if works else [
        "P.count starts with something that has to run"])


def test_what_is_wrong_inside_a_start_value_is_found() -> None:
    for bad, rule in ((op("add", num(1), TRUE), "operation"), (Read(G), "declared"),
                      (Convert(num(1, FixedInt(7)), I32), "type")):
        assert rule in {x.rule for x in check(variable(COUNT, bad))}


def test_start_values_that_lead_back_are_each_told() -> None:
    p = variable(COUNT, Read(TOTAL), GlobalDecl(TOTAL, I32, value=Read(COUNT)))
    assert [(x.rule, x.text) for x in check(p)] == [
        ("start value", f"what P.{n} starts with leads back to itself") for n in ("count", "total")]


def test_a_start_value_is_no_part_of_a_function() -> None:
    assert [x.rule for x in check(parameter(replace(num(1), number=0)))] == ["numbers"]


def test_start_order() -> None:
    """A variable stands behind those that it reads, and a wrong program has an order, too."""
    a, b, c = (Global("main", "P", n) for n in "abc")
    reads = {a: Read(b), b: op("add", Read(c), Read(c)), c: num(1)}

    def order(reads: dict[Global, Value]) -> list[str]:
        p = replace(program(), globals=tuple(GlobalDecl(g, I32, value=v) for g, v in reads.items()))
        index = Index(p)
        assert index.class_vars[P] == index.start_order
        return [g.place.name for g in index.start_order]

    assert order(reads) == ["c", "b", "a"]
    assert order({g: num(1) for g in (b, a, c)}) == ["b", "a", "c"]
    assert sorted(order({**reads, c: Read(a)})) == ["a", "b", "c"]


def test_class_variables_are_the_globals_of_the_class() -> None:
    other = Global("main", None, "count")
    count = GlobalDecl(COUNT, I32)
    p = replace(program(), globals=(count, GlobalDecl(other, I32)))
    assert Index(p).class_vars[P] == (count,)
    assert Index(p).class_vars[R] == ()


# A value of every kind; none is a `Frozen`.
VALUES_OF_EVERY_KIND: dict[str, Value] = {
    "Literal": num(1), "Read": read("x"), "Move": Move(Local("p")), "global": Read(G),
    "Borrow": borrow("p"),
    "Copy": Copy(borrow("p")), "Op": op("add", num(1), num(2)),
    "Convert": Convert(num(1), BigInt()),
    "Logic": Logic(LogicOp.OR, TRUE, TRUE),
    "Call": call(AREA.id, num(1), num(2)), "new": call(P_INIT.id, num(1), new=True),
    "Construct": Construct(OBJECT, (num(1),)), "Choose": Choose(TRUE, num(1), num(2)),
    "Block": Block((), num(1)),
}


@pytest.mark.parametrize("kind", VALUES_OF_EVERY_KIND)
def test_the_type_of_every_value_is_known(kind: str) -> None:
    p = with_body(Return(VALUES_OF_EVERY_KIND[kind]), result=ClassType(FROZEN))
    p = replace(p, globals=(GlobalDecl(G, I32),))
    assert [x.rule for x in check(p)] == ["result"]
    f = next(f for f in p.functions if f.id.name == "f")
    assert Typing(Index(p), f).value(VALUES_OF_EVERY_KIND[kind]) is not None


@pytest.mark.parametrize("rule, v", [
    ("literal", Literal(True, I32)), ("operation", op("add", num(1))),
    ("operation", op("add", num(1))), ("elements", Construct(I32, ())),
    ("elements", Construct(array_of(I32, 2), ())), ("elements", Construct(OBJECT, ())),
    ("elements", Construct(list_of(I32), ())), ("declared", Construct(NO_CLASS, ())),
])
def test_a_value_with_a_mistake_inside_keeps_its_type(rule: str, v: Value) -> None:
    problems = check(with_body(Return(v), result=ClassType(FROZEN)))
    assert [p.rule for p in problems] == [rule, "result"]


def test_what_is_wrong_is_named() -> None:
    def text_of(p: Program) -> str:
        (problem,) = check(p)
        return problem.text

    twice = BROKEN["declared"]
    assert "area" in text_of(twice["function twice"]) and "FuncId" not in text_of(
        twice["function twice"])
    assert "Array" in text_of(twice["class twice"]) and "ClassId" not in text_of(
        twice["class twice"])
    assert "Global(" not in text_of(twice["global twice"])
    assert text_of(BROKEN["operation"]["check it cannot have"]) == "lt has no check overflow"


def test_what_a_reference_held_by_a_readonly_object_refers_to_is_readonly() -> None:
    p = with_body()
    held = LocalDecl("h", Ref(ClassType(HOLDER, (I32,)), readonly=True))
    typing = Typing(Index(p), main(locals=(held,)))
    assert typing.value(Read(through("h", "other"))) == Ref(ClassType(FROZEN), readonly=True)


def test_types_the_checker_does_not_ask_for() -> None:
    typing = Typing(Index(program()), main(locals=(LocalDecl("t", T), LocalDecl("p", OBJECT))))
    assert typing.value(Logic(LogicOp.AND, TRUE, TRUE)) == BOOL
