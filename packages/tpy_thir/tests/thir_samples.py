"""Small programs written by hand as THIR, with the part of the library they
call. Every sample is one function `f` of `main`."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from tpy_thir import (
    SELF, Argument, BigInt, Binding, BindingKind, Block, Bool, Borrow, Borrowed, BuiltinDecl, Bytes,
    Call, Change, Check, Choose, ClassDecl, ClassId, ClassType, Construct, Copy, Count, Effects,
    Element, Elements, ExprStmt, Field, FieldDecl, Fixed, FixedInt, Float, ForEach, FuncId,
    FunctionDecl, FunctionKind, If, Literal, Local, LocalDecl, LocalKind, Logic, LogicOp, Module,
    NativeClass, NativeFunction, Op, Operation, ParamDecl, Move, ParamKind, Path, Pointee, Program,
    ProtocolDecl, Read, Ref, Return, Stmt, Store, Str, Type, TypeParam, TypeVar, Unit, Use, Value,
    Walk, substitute, walk,
)

I32 = FixedInt(32)
STR = Str()
BOOL = Bool()
UNIT = Unit()
T = TypeVar("T")

LIST = ClassId("builtins", "list")
ITERATOR = ClassId("typing", "Iterator")
ITERABLE = ClassId("typing", "Iterable")
ARRAY = ClassId("tpy", "Array")
EQUATABLE = ClassId("tpy", "Equatable")
VALUE_TYPE = ClassId("tpy", "ValueType")
REFERENCE_TYPE = ClassId("tpy", "ReferenceType")
SPAN = ClassId("tpy", "Span")
SLICE = ClassId("tpy", "basic_slice")
P = ClassId("main", "P")
R = ClassId("main", "R")
ITEM = ClassId("main", "Item")


def list_of(t: Type) -> ClassType:
    return ClassType(LIST, (t,))


def array_of(t: Type, n: int) -> ClassType:
    return ClassType(ARRAY, (t, n))


# ------------------------------------------------------------ short forms

def num(n: int, t: Type = I32) -> Literal:
    return Literal(n, t)


def text(s: str) -> Literal:
    return Literal(s, STR)


def read(name: str) -> Read:
    return Read(Local(name))


def borrow(name: str) -> Borrow:
    return Borrow(Local(name))


def through(name: str, field: str) -> Field:
    """`(*name).field`"""
    return Field(Pointee(read(name)), field)


def op(name: str, *args: Value, checks: tuple[str, ...] = (), type: Type = I32) -> Op:
    return Op(Operation(name), args, frozenset(map(Check, checks)), type)


def params(*names: str, **more: str | Type) -> tuple[TypeParam, ...]:
    """`params("T", N="number", I=iterable_of(T))`: a kind, or a bound."""
    return (*map(TypeParam, names), *(
        TypeParam(n, ParamKind(x)) if isinstance(x, str) else TypeParam(n, bound=x)
        for n, x in more.items()))


# Every function made here or by `declare`, and the classes of values.
DECLARED: dict[FuncId, FunctionDecl] = {}
VALUES = {SPAN, SLICE}


def declare(f: FunctionDecl) -> FunctionDecl:
    DECLARED[f.id] = f
    return f


def iterator_of(t: Type) -> ClassType:
    return ClassType(ITERATOR, (t,))


def iterable_of(t: Type) -> ClassType:
    return ClassType(ITERABLE, (t,))


def in_call(t: Type, f: FunctionDecl, types: tuple[Type | int, ...]) -> Type:
    def by_value(t: Type) -> bool:
        return (not isinstance(t, (ClassType, TypeVar))
                or isinstance(t, ClassType) and t.id in VALUES)
    me = {SELF.name: ClassType(ClassId(f.id.module, f.id.owner or ""), types)}
    return substitute(t, me | dict(zip((p.name for p in f.type_params), types)), by_value)


def call(func: FuncId, *args: Value, types: tuple[Type | int, ...] = (), gives: Type | None = None,
         elements: Elements | None = None, **flags: bool) -> Call:
    """`gives`: where it is not what the function declares. `elements`: of the
    first argument."""
    if gives is None:
        f = DECLARED[func]
        gives = in_call(target_of(f.params[0].type) if flags.get("new") else f.result, f, types)
    return Call(Fixed(func, **flags), types, args, gives,
                ((0, elements),) if elements is not None else ())


def reads_given(fn: FunctionDecl) -> list[tuple[Store | Return | ForEach, int]]:
    """The stores and returns that give what a variable or field has, and the loops over numbers
    that go by it, each with the number of that read."""
    found: list[tuple[Store | Return | ForEach, int]] = []
    for s in walk(fn.statements):
        given: tuple[Value | None, ...] = ()
        if isinstance(s, (Store, Return)):
            given = (s.value,)
        elif isinstance(s, ForEach) and isinstance(s.source, Count):
            given = s.source.start, s.source.stop, s.source.step
        for v in given:
            while isinstance(v, Block):
                v = v.value
            if isinstance(v, Read) and v.number is not None:
                found.append((s, v.number))
    return found


def target_of(t: Type) -> Type:
    return t.target if isinstance(t, Ref) else t


# ------------------------------------------------------------- the library

def library(id: FuncId, params: tuple[ParamDecl, ...], result: Type, cpp: str,
            effects: Effects = Effects(), *, spelling: BindingKind = BindingKind.TEMPLATE,
            kind: FunctionKind = FunctionKind.METHOD,
            type_params: tuple[TypeParam, ...] = params("T")) -> FunctionDecl:
    native = NativeFunction(effects, {"cpp": Binding(spelling, cpp)})
    return declare(FunctionDecl(id, params, result, native, kind, type_params, may_interrupt=False))


LIST_NEW = FuncId("builtins", "list", "__init__")
LIST_FROM = FuncId("builtins", "list", "__init__", 1)
LIST_GET = FuncId("builtins", "list", "__getitem__")
LIST_SLICE = FuncId("builtins", "list", "__getitem__", 2)
LIST_AT = FuncId("builtins", "list", "unchecked_get")
LIST_APPEND = FuncId("builtins", "list", "append")
LIST_CONTAINS = FuncId("builtins", "list", "__contains__")
LIST_ITER = FuncId("builtins", "list", "__iter__")
LIST_ITER_OWNED = FuncId("builtins", "list", "__iter__", 1)
ITER = FuncId("typing", "Iterable", "__iter__")
NEXT = FuncId("typing", "Iterator", "__next__")
ITER_SELF = FuncId("typing", "Iterator", "__iter__")
_FUNCS = "tpy._builtins._funcs"
NEXT_VALUE = FuncId(_FUNCS, None, "next", 1)
NEXT_OBJECT = FuncId(_FUNCS, None, "next", 2)


def over(value: Value, element: Type, iter: FuncId = LIST_ITER, use: Use | None = None,
         item: Type | None = None, next: FuncId = NEXT, direct: bool = False) -> Walk:
    """A walk over a list; `item`: what the list holds, where that is not what an
    `element` is or refers to."""
    held = item or target_of(element)
    given = Ref(held) if isinstance(element, Ref) or use is not None else held
    return Walk(value, iter, next, (held,), (given,), element if use is None else given,
                use or (Use.BORROWS if isinstance(element, Ref) else Use.TAKES), direct)


def _touches(*reads: Path, known: bool = True, **more: Any) -> Effects:
    return Effects(known, frozenset(reads), **more)


def _paths(*ps: Path) -> frozenset[Path]:
    return frozenset(ps)


_ME, _RO = ParamDecl("self", Ref(list_of(T))), ParamDecl("self", Ref(list_of(T), readonly=True))
_INDEX = ParamDecl("index", I32)
_SELF, _FIRST = Path(0), Path(1)
_AT_INDEX = Path(0, (Element(Argument(1)),))
_PROTOCOL_ME = ParamDecl("self", Ref(SELF))

# As the compiler reads them out of the library.
LIBRARY: tuple[FunctionDecl, ...] = (
    library(LIST_NEW, (_RO,), UNIT, "std::vector<{T}>()", _touches(_SELF), kind=FunctionKind.INIT),
    library(LIST_FROM, (_RO, ParamDecl("iterable", TypeVar("I"))), UNIT,
            "::tpy::construct<std::vector<{T}>>({0})", _touches(_SELF, _FIRST),
            kind=FunctionKind.INIT, type_params=params("T", I=iterable_of(T))),
    library(LIST_GET, (_ME, _INDEX), Borrowed(T), "tpy::__getitem__",
            _touches(_FIRST, _AT_INDEX, result_from=_paths(_AT_INDEX)),
            spelling=BindingKind.FUNCTION),
    library(LIST_SLICE, (_ME, ParamDecl("index", ClassType(SLICE))), ClassType(SPAN, (T,)),
            "::tpy::list_slice({self}, {0})",
            _touches(_SELF, _FIRST, result_from=_paths(_SELF, _FIRST))),
    library(LIST_AT, (_ME, _INDEX), Borrowed(T), "{self}[static_cast<std::size_t>({0})]",
            _touches(_FIRST, _AT_INDEX, result_from=_paths(_AT_INDEX))),
    library(LIST_APPEND, (_ME, ParamDecl("object", T, owned=True)), UNIT, "push_back",
            _touches(_SELF, _FIRST, writes=frozenset({(_SELF, Change.RESIZES)}),
                     keeps=frozenset({(Path(0, (Element(),)), _FIRST)})),
            spelling=BindingKind.METHOD),
    library(LIST_CONTAINS, (_RO, ParamDecl("value", Borrowed(TypeVar("U"), readonly=True))), BOOL,
            "tpy::seq_contains", _touches(_SELF, _FIRST), spelling=BindingKind.FUNCTION,
            type_params=params(T=ClassType(EQUATABLE), U="any")),
    *(library(FuncId(c.module, c.name, "__iter__"),
              (ParamDecl("self", Ref(ClassType(c, tuple(TypeVar(p.name) for p in ps)),
                                     readonly=True)),),
              iterator_of(Borrowed(T)), "tpy::__iter__",
              _touches(_SELF, result_from=_paths(_SELF)), spelling=BindingKind.FUNCTION,
              type_params=ps)
      for c, ps in ((LIST, params("T")), (ARRAY, params("T", N="number")))),
    *(library(FuncId(c.module, c.name, "__iter__", 1),
              (ParamDecl("self", ClassType(c, tuple(TypeVar(p.name) for p in ps)), owned=True),),
              iterator_of(T), "tpy::own_iter", _touches(_SELF, known=False),
              spelling=BindingKind.FUNCTION,
              type_params=ps)
      for c, ps in ((LIST, params("T")), (ARRAY, params("T", N="number")))),
    FunctionDecl(ITER, (_PROTOCOL_ME,), iterator_of(T), None, FunctionKind.METHOD, params("T"),
                 may_interrupt=True),
    FunctionDecl(NEXT, (_PROTOCOL_ME,), T, None, FunctionKind.METHOD, params("T"),
                 may_interrupt=True),
    FunctionDecl(ITER_SELF, (_PROTOCOL_ME,), Borrowed(SELF), None, FunctionKind.METHOD,
                 params("T"), may_interrupt=True),
    *(library(id, (ParamDecl("iterator", Borrowed(TypeVar("I"))), ParamDecl("default", t)), t,
              "tpy::next_or",
              _touches(_SELF, _FIRST, known=False, result_from=_paths(source, _FIRST)),
              spelling=BindingKind.FUNCTION, kind=FunctionKind.FUNCTION, type_params=ps)
      for id, t, ps, source in (
          (NEXT_VALUE, T, (TypeParam("T", ParamKind.VALUE, ClassType(VALUE_TYPE)),
                           TypeParam("I", bound=iterator_of(T))), _SELF),
          (NEXT_OBJECT, Borrowed(T), (TypeParam("T", ParamKind.OBJECT, ClassType(REFERENCE_TYPE)),
                                      TypeParam("I", bound=iterator_of(Borrowed(T)))),
           Path(0, (Element(),))))),
)

LIBRARY_CLASSES = (
    ClassDecl(LIST, params("T"), NativeClass({"cpp": Binding(BindingKind.TYPE, "::std::vector")}),
              copyable=("T",), home="tpy._builtins._list"),
    ClassDecl(ARRAY, params("T", N="number"),
              NativeClass({"cpp": Binding(BindingKind.TYPE, "::std::array")}, fixed_array=True),
              copyable=("T",), home="tpy._core._containers"),
    ClassDecl(SPAN, params("T"),
              NativeClass({"cpp": Binding(BindingKind.TYPE, "::std::span")}, carries_ref=True),
              value=True, copyable=(), home="tpy._core._containers"),
    ClassDecl(SLICE, (), NativeClass({"cpp": Binding(BindingKind.TYPE, "::tpy::BasicSlice")}),
              value=True, copyable=(), home="tpy._builtins._types"),
)

# Only where an output has to write the types: a program that needs none has none of these.
BUILTINS = tuple(BuiltinDecl(ClassId(module, name), t, {"cpp": Binding(BindingKind.TYPE, cpp)})
                 for module, name, t, cpp in (
    ("builtins", "bool", BOOL, "::bool"), ("builtins", "int", BigInt(), "::tpy::BigInt"),
    ("builtins", "float", Float(), "::double"), ("tpy", "float32", Float(32), "::float"),
    ("builtins", "str", STR, "::std::string"), ("builtins", "bytes", Bytes(), "::tpy::Bytes"),
    *(("tpy", f"{sign}int{bits}", FixedInt(bits, not sign), f"::{sign}int{bits}_t")
      for sign in ("", "u") for bits in (8, 16, 32, 64))))
VIEWS = tuple(ClassDecl(ClassId("tpy", name), (), NativeClass(
    {"cpp": Binding(BindingKind.TYPE, cpp)}, carries_ref=True, like=t), value=True, copyable=(),
    home=f"tpy._core.{home}")
              for name, t, cpp, home in (("StrView", STR, "::std::string_view", "_types"),
                                         ("BytesView", Bytes(), "::tpy::BytesView", "_bytes_view")))


def is_kept(name: str) -> bool:
    """Whether C++ keeps a word for itself, as an output is told."""
    return name in {b.bindings["cpp"].text.removeprefix("::") for b in BUILTINS} | {"long", "new"}


def cpp_type(name: str | None) -> dict[str, Binding]:
    return {"cpp": Binding(BindingKind.TYPE, name)} if name is not None else {}


def named(**names: str | None) -> tuple[BuiltinDecl, ...]:
    """The built-in types, some with another name in C++, or with none."""
    assert names.keys() <= {b.id.name for b in BUILTINS}
    return tuple(replace(b, bindings=cpp_type(names[b.id.name])) if b.id.name in names else b
                 for b in BUILTINS)


def named_views(**names: str | None) -> tuple[ClassDecl, ...]:
    assert names.keys() <= {v.id.name for v in VIEWS}
    return tuple(replace(v, fields=replace(v.native, bindings=cpp_type(names[v.id.name])))
                 if v.id.name in names and v.native is not None else v for v in VIEWS)


PROTOCOLS = (
    ProtocolDecl(ITERATOR, params("T")), ProtocolDecl(ITERABLE, params("T")),
    ProtocolDecl(EQUATABLE), ProtocolDecl(VALUE_TYPE), ProtocolDecl(REFERENCE_TYPE),
)


# ------------------------------------------------- what the samples share

def func(name: str, *params: tuple[str, Type], result: Type = UNIT,
         body: tuple[Stmt, ...] | None = ()) -> FunctionDecl:
    ps = tuple(ParamDecl(n, t, owned=isinstance(t, ClassType)) for n, t in params)
    return declare(FunctionDecl(FuncId("main", None, name), ps, result, body, may_interrupt=False))


def init_of(cls: ClassId, *fields: tuple[str, Type]) -> FunctionDecl:
    """`def __init__(self, a, ..): self.a = a; ..`"""
    return declare(FunctionDecl(
        FuncId(cls.module, cls.name, "__init__"),
        (ParamDecl("self", Ref(ClassType(cls))), *(ParamDecl(n, t) for n, t in fields)), UNIT,
        tuple(Store(through("self", n), read(n)) for n, _ in fields), FunctionKind.INIT,
        may_interrupt=False))


P_INIT = init_of(P, ("n", I32))
R_INIT = init_of(R, ("name", STR))
ITEM_INIT = init_of(ITEM, ("n", I32))
BUMP = declare(FunctionDecl(
    FuncId("main", "Item", "bump"),
    (ParamDecl("self", Ref(ClassType(ITEM))), ParamDecl("by", I32)), UNIT,
    (Store(through("self", "n"),
           op("add", Read(through("self", "n")), read("by"), checks=("overflow",))),),
    FunctionKind.METHOD, may_interrupt=False))

CLASSES = tuple(
    ClassDecl(c, (), (FieldDecl(field, t),), copyable=())
    for c, field, t in ((P, "n", I32), (R, "name", STR), (ITEM, "n", I32)))

AREA = func("area", ("w", I32), ("h", I32), result=I32, body=(
    If(op("lt", read("w"), num(0), type=BOOL), (Return(num(0)),)),
    Return(op("add", op("mul", read("w"), read("h"), checks=("overflow",)), num(1),
              checks=("overflow",))),
))
SHOW = func("show", ("s", STR), ("n", I32), body=None)
RENAME = func("rename", ("r", Ref(ClassType(R))), result=I32,
              body=(Store(through("r", "name"), text("new")), Return(num(1))))
RENAMED = func("renamed", ("r", Ref(ClassType(R))), ("old", STR), body=(
    Store(through("r", "name"), text("new")), ExprStmt(call(SHOW.id, read("old"), num(3)))))
MK = func("mk", ("s", STR), ("n", I32), result=ClassType(P),
          body=(Return(call(P_INIT.id, read("n"), new=True)),))
PICK = func("pick", ("s", STR), ("n", I32), result=BOOL,
            body=(Return(op("eq", read("n"), num(1), type=BOOL)),))
USE = func("use", ("s", STR), body=(ExprStmt(call(SHOW.id, read("s"), num(0))),))
SAY = func("say", ("s", STR), ("n", I32), result=I32,
           body=(ExprStmt(call(SHOW.id, read("s"), read("n"))), Return(read("n"))))
TAKE = func("take", ("p", Ref(ClassType(P))), result=I32, body=(Return(Read(through("p", "n"))),))
LITS = func("lits", ("n", I32), result=list_of(I32), body=None)
KEEP = func("keep", ("p", ClassType(P)), body=())

HELPERS = (P_INIT, R_INIT, ITEM_INIT, BUMP, AREA, SHOW, RENAME, RENAMED, MK, PICK, USE, SAY, TAKE,
           LITS, KEEP)


def program(*functions: FunctionDecl, classes: tuple[ClassDecl, ...] = (),
            protocols: tuple[ProtocolDecl, ...] = (),
            builtins: tuple[BuiltinDecl, ...] = ()) -> Program:
    """The library and the helpers, and `functions` after them."""
    return Program(tuple(map(Module, ("typing", "tpy", "builtins", _FUNCS, "main"))),
                   (*LIBRARY, *HELPERS, *functions), (*LIBRARY_CLASSES, *CLASSES, *classes),
                   (*PROTOCOLS, *protocols), (),
                   "main", builtins)


def main(*body: Stmt, locals: tuple[LocalDecl, ...] = (), params: tuple[tuple[str, Type], ...] = (),
         result: Type = UNIT) -> FunctionDecl:
    f = func("f", *params, result=result, body=body)
    return FunctionDecl(f.id, f.params, result, body, locals=locals, may_interrupt=False)


# ------------------------------------------------------------- the samples

_NAME = Read(Field(Local("r"), "name"))
_RENAME = call(RENAME.id, borrow("r"))
_MAKE_R = Store(Local("r"), call(R_INIT.id, text("old"), new=True))
_R = LocalDecl("r", ClassType(R))

# a text that something changes while it is in use
SHOW_RENAME = main(
    ExprStmt(call(SHOW.id, Read(through("r", "name")), call(RENAME.id, read("r")))),
    ExprStmt(call(RENAMED.id, read("r"), Read(through("r", "name")))),
    params=(("r", Ref(ClassType(R))),))
SAVE_PLACES = main(
    _MAKE_R,
    Store(Local("z"), call(MK.id, _NAME, _RENAME)),
    If(Logic(LogicOp.AND, read("ready"), call(PICK.id, _NAME, _RENAME)),
       (ExprStmt(call(USE.id, text("one"))),),
       (If(call(PICK.id, _NAME, _RENAME), (ExprStmt(call(USE.id, text("two"))),)),)),
    params=(("ready", BOOL),), locals=(_R, LocalDecl("z", ClassType(P))))

# when order costs a local
_AT = {n: call(LIST_GET, borrow(n), read("i"), types=(I32,)) for n in ("xs", "ys")}
ORDER = main(
    Store(Local("xs"), call(LIST_NEW, new=True, types=(I32,))),
    Store(Local("ys"), call(LIST_NEW, new=True, types=(I32,))),
    Store(Local("a"), op("add", _AT["xs"], _AT["ys"], checks=("overflow",))),
    Store(Local("b"), op("add", call(SAY.id, text("one"), num(1)),
                         call(SAY.id, text("two"), num(2)), checks=("overflow",))),
    Store(Local("zs"), Construct(array_of(I32, 2), (
        call(SAY.id, text("a"), num(1)),
        op("sub", call(SAY.id, text("b"), num(2)), call(SAY.id, text("c"), num(3)),
           checks=("overflow",))))),
    params=(("i", I32),),
    locals=(LocalDecl("xs", list_of(I32)), LocalDecl("ys", list_of(I32)), LocalDecl("a", I32),
            LocalDecl("b", I32), LocalDecl("zs", array_of(I32, 2))))

# `say("in", 9) in lits(1)`: a method of the right side, which Python runs second
CONTAINS = main(
    Store(Local("c"), Block(
        (Store(Local("_v"), call(SAY.id, text("in"), num(9))),
         Store(Local("_l"), call(LITS.id, num(1)))),
        call(LIST_CONTAINS, borrow("_l"), read("_v"), types=(I32, I32)))),
    locals=(LocalDecl("c", BOOL), LocalDecl("_v", I32, LocalKind.HIDDEN),
            LocalDecl("_l", list_of(I32), LocalKind.HIDDEN)))

# the loops
LOOPS = main(
    Store(Local("names"), call(LIST_NEW, new=True, types=(STR,))),
    Store(Local("out"), call(LIST_NEW, new=True, types=(I32,))),
    ForEach(Local("n"), over(borrow("names"), STR, direct=True), (
        ExprStmt(call(LIST_APPEND, borrow("out"), num(1), types=(I32,))),
        ExprStmt(call(USE.id, read("n"))))),
    ForEach(Local("i"), Count(num(0), read("k"), num(1)), (
        Store(Local("t"), op("add", read("t"), op("mul", read("i"), read("i"),
                                                  checks=("overflow",)), checks=("overflow",))),)),
    params=(("k", I32), ("t", I32)),
    locals=(LocalDecl("names", list_of(STR)), LocalDecl("out", list_of(I32)), LocalDecl("n", STR),
            LocalDecl("i", I32)))

# lists and objects
LISTS = main(
    Store(Local("xs"), call(
        LIST_FROM, Construct(array_of(ClassType(ITEM), 2), (
            call(ITEM_INIT.id, num(1), new=True), call(ITEM_INIT.id, num(2), new=True))),
        types=(ClassType(ITEM), array_of(ClassType(ITEM), 2)), new=True,
        elements=Elements.NOTHING)),
    ExprStmt(call(LIST_APPEND, borrow("xs"), call(ITEM_INIT.id, num(3), new=True),
                  types=(ClassType(ITEM),))),
    ExprStmt(call(BUMP.id, call(LIST_GET, borrow("xs"), num(0), types=(ClassType(ITEM),)), num(5))),
    locals=(LocalDecl("xs", list_of(ClassType(ITEM))),))

# one name, several objects
REBIND = main(
    Store(Local("_o1"), call(P_INIT.id, num(1), new=True)),
    Store(Local("q"), borrow("_o1")),
    Store(Local("r"), read("q")),
    Store(Local("_o2"), call(P_INIT.id, num(2), new=True)),
    Store(Local("q"), borrow("_o2")),
    Store(through("r", "n"), num(5)),
    locals=(LocalDecl("q", Ref(ClassType(P))), LocalDecl("r", Ref(ClassType(P))),
            LocalDecl("_o1", ClassType(P), LocalKind.HIDDEN),
            LocalDecl("_o2", ClassType(P), LocalKind.HIDDEN)))

# what the print macro writes, and a new object where a reference is taken
PRINT = main(
    ExprStmt(Block((
        Store(Local("_p0"), call(SAY.id, text("c"), num(1))),
        Store(Local("_p1"), call(SAY.id, text("d"), num(2))),
        ExprStmt(call(SHOW.id, text("first"), read("_p0"))),
        ExprStmt(call(SHOW.id, text("second"), read("_p1"))),
        ExprStmt(call(USE.id, Choose(op("lt", read("_p0"), read("_p1"), type=BOOL),
                                     text("up"), text("down"))))),
        Literal(None, UNIT))),
    ExprStmt(Block((Store(Local("_h"), call(P_INIT.id, num(4), new=True)),),
                   call(TAKE.id, borrow("_h")))),
    Store(Local("p"), call(P_INIT.id, num(7), new=True)),
    ExprStmt(call(KEEP.id, Copy(borrow("p")))),
    ExprStmt(call(KEEP.id, Move(Local("p")))),
    locals=(LocalDecl("_p0", I32, LocalKind.HIDDEN), LocalDecl("_p1", I32, LocalKind.HIDDEN),
            LocalDecl("_h", ClassType(P), LocalKind.HIDDEN),
            LocalDecl("p", ClassType(P))))

SAMPLES = {"numbers": AREA, "changed text": SHOW_RENAME, "save places": SAVE_PLACES,
           "order": ORDER, "contains": CONTAINS, "loops": LOOPS,
           "lists": LISTS, "rebind": REBIND, "print": PRINT}


def sample(name: str) -> Program:
    f = SAMPLES[name]
    return program(*(() if f is AREA else (f,)))
