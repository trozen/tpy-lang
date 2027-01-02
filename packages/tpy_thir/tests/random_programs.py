"""Random programs that use every node, every type and every kind of
declaration. They mean nothing and most are wrong; only the names they use are
declared, which is all the text form asks for. Names are chosen to be mistaken:
a local called `read`, a class called `T` or `i32`, a type parameter called
`str`, one name in two modules."""

from __future__ import annotations

import math
import struct
from collections.abc import Callable
from random import Random

from tpy_thir import (
    AnyPath, Argument, BigInt, Binding, BindingKind, Block, Bool, Borrow, Borrowed, Break,
    BuiltinDecl, Bytes, Call, Change, Check, Char, Choose, ClassDecl, ClassId, ClassType, Clear,
    Construct, Continue, Convert, Copy, Count, Effects, Element, Elements, ExprStmt, Failure, Field,
    FieldDecl, Fixed, FixedInt, Float, ForEach, FuncId, FunctionDecl, FunctionKind, Global,
    GlobalDecl, If, Literal, Local, LocalDecl, LocalKind, Logic, LogicOp, Module, NativeClass,
    NativeFunction, Op, Operation, Move, ParamDecl, ParamKind, Path, Place, Pointee, Program,
    ProtocolDecl, Read, Ref, Result, Return, Stmt, Store, Str, Type, TypeParam, TypeVar, Unit, Use,
    Value, Walk, While, number,
)

LOCALS = ("x", "read", "expr", "add", "block", "_h", "effects", "any", "result", "lines", "new",
          "clear", "hidden", "foreach", "inf", "flag", "True",
          "\u0928\u092e\u0938\u094d\u0924\u0947")
MODULES = ("m", "a", "a.b", "main", "new", "checked")
CLASSES = (("a", "b"), ("m", "P"), ("main", "P"), ("main", "T"), ("m", "i32"), ("m", "Out.In"),
           ("main", "str"), ("m", "new"), ("a", "readonly"), ("new", "a\u0301"), ("m", "Self"),
           ("a", "value"), ("main", "number"))
TYPE_PARAMS = ((), ("T",), ("T", "U"), ("i32", "str"), ("readonly", "borrowed"), ("P", "unit"),
               ("elements", "copyable"), ("value", "object"))
TEXTS = ("", "plain", 'q"\\', "line\nend\r\t", "za\u017c\xf3\u0142\u0107 \U0001f600",
         "\ud83d\ude00",
         "a; b } # 4", "'")
PLAIN = (FixedInt(8), FixedInt(64, False), Float(32), Float(64), Bool(), Char(), Str(), Bytes(),
         BigInt(), Unit())
VALUES = (0, -7, 10 ** 30, -(1 << 20000), 1.5, 0.0, -0.0, 1e300, 5e-324, math.inf, -math.inf,
          float("nan"), -math.nan, *(struct.unpack("<d", struct.pack("<Q", bits))[0] for bits in (
              0x7ff8000000000001, 0xfff8000000abcdef)),
          True, False, None, b"", b"it's \"x\" \x00\xff", *TEXTS)




class Maker:
    def __init__(self, seed: int) -> None:
        self.r = Random(seed)
        self.scope: tuple[str, ...] = ()
        self.classes = [ClassId(*c) for c in self.r.sample(CLASSES, self.r.randint(1, 6))]
        # The names of both are used for types.
        self.protocols = {c for c in self.classes if self.r.random() < 0.3}
        self.globals = [Global("m", None, "g"), Global("main", None, "g"), Global("m", "P", "g"),
                        Global("a", "b", "c"), Global("a.b", None, "c")]
        self.funcs = list(dict.fromkeys(self.func_id() for _ in range(12)))

    def some[X](self, make: Callable[[], X], most: int = 3) -> tuple[X, ...]:
        return tuple(make() for _ in range(self.r.randint(0, most)))

    def maybe[X](self, make: Callable[[], X]) -> X | None:
        return make() if self.r.random() < 0.5 else None

    def func_id(self) -> FuncId:
        r = self.r
        owner = r.choice((None, "P", "b", "new"))
        return FuncId(r.choice(MODULES), owner, r.choice(("f", "new", "__init__", "checked")),
                      r.choice((0, 0, 1, 2, 17)))

    def type(self, depth: int = 2) -> Type:
        r = self.r
        k = r.randrange(7) if depth else 0
        if k == 1:
            return Ref(self.type(depth - 1), r.random() < 0.5)
        if k == 2:
            return Borrowed(self.type(depth - 1), r.random() < 0.5)
        if k == 3 and self.scope:
            return TypeVar(r.choice(self.scope))
        if k > 3:
            return self.cls(depth)
        return r.choice(PLAIN)

    def cls(self, depth: int = 1) -> ClassType:
        return ClassType(self.r.choice(self.classes), self.type_args(depth - 1))

    def type_args(self, depth: int = 1) -> tuple[Type | int, ...]:
        return self.some(lambda: self.type(depth) if self.r.random() < 0.8 else self.r.randrange(9),
                         2)

    def place(self, depth: int) -> Place:
        r = self.r
        k = r.randrange(6) if depth > 0 else r.randrange(3)
        if k == 2:
            return r.choice(self.globals)
        if k == 3:
            return Field(self.place(depth - 1), r.choice(LOCALS))
        if k > 3:
            return Pointee(Read(self.place(depth - 1)) if k == 4 else self.value(depth - 1))
        return Local(r.choice(LOCALS))

    def value(self, depth: int) -> Value:
        r, d = self.r, depth - 1
        k = r.randrange(11) if depth > 0 else r.randrange(3)
        if k == 0:
            return self.literal()
        if k == 1:
            return (Move if r.random() < 0.3 else Read)(self.place(d))
        if k == 2:
            return Borrow(self.place(d))
        if k == 3:
            return Copy(self.value(d))
        if k == 4:
            checks = frozenset(r.sample(tuple(Check), r.randrange(3)))
            return Op(r.choice(tuple(Operation)), self.values(d), checks, self.type())
        if k == 5:
            return Logic(r.choice(tuple(LogicOp)), self.value(d), self.value(d))
        if k == 6:
            args = self.values(d)
            return Call(self.target(), self.type_args(), args, self.type(),
                        tuple((n, r.choice(tuple(Elements))) for n in range(len(args))
                              if r.random() < 0.3),
                        self.maybe(lambda: tuple(r.sample(range(len(args)), len(args)))))
        if k == 7:
            return Construct(self.type(), self.values(d))
        if k == 9:
            return Convert(self.value(d), self.type(), r.random() < 0.5)
        if k == 8:
            return Choose(self.value(d), self.value(d), self.value(d))
        return Block(self.body(d), self.value(d))

    def values(self, depth: int) -> tuple[Value, ...]:
        return self.some(lambda: self.value(depth))

    def target(self) -> Fixed:
        return Fixed(self.r.choice(self.funcs), self.r.random() < 0.5)

    def body(self, depth: int) -> tuple[Stmt, ...]:
        return self.some(lambda: self.stmt(depth))

    def stmt(self, depth: int) -> Stmt:
        r, d = self.r, depth - 1
        k = r.randrange(9) if depth > 0 else r.randrange(5)
        local = r.choice(LOCALS)
        if k == 0:
            return Store(self.place(d), self.value(d))
        if k == 1:
            return Clear(Local(local))
        if k == 2:
            return Break()
        if k == 3:
            return Continue()
        if k == 4:
            return Return(self.maybe(lambda: self.value(d)))
        if k == 5:
            return ExprStmt(self.value(d))
        if k == 6:
            return If(self.value(d), self.body(d), self.body(d))
        if k == 7:
            return While(self.value(d), self.body(d))
        source = (Walk(self.value(d), r.choice(self.funcs), r.choice(self.funcs),
                       self.type_args(), self.type_args(), self.type(),
                       r.choice(tuple(Use)), r.random() < 0.5)
                  if r.random() < 0.5 else
                  Count(self.value(d), self.value(d), self.value(d)))
        return ForEach(Local(local), source, self.body(d))

    def path(self, params: int) -> Path | AnyPath:
        r = self.r

        def step() -> str | Element:
            return r.choice(("n", "read", Element(), Element(3), Element(-1),
                             *(Element(Argument(k)) for k in range(params))))

        if r.random() < 0.2:
            return AnyPath(r.choice(self.classes), step())
        root = r.choice((*range(params), r.choice(self.globals), Result()))
        return Path(root, self.some(step))

    def paths(self, params: int) -> tuple[Path | AnyPath, ...]:
        return tuple(dict.fromkeys(self.some(lambda: self.path(params))))

    def effects(self, params: int) -> Effects:
        r = self.r
        return Effects(
            r.random() < 0.5, frozenset(self.paths(params)),
            frozenset((p, r.choice(tuple(Change))) for p in self.paths(params)),
            frozenset((p, self.path(params)) for p in self.paths(params)),
            frozenset(self.paths(params)),
            r.random() < 0.5,
            frozenset(self.some(lambda: r.choice((Failure.ANY, Failure.CHECK, *TEXTS)))))

    def bindings(self) -> dict[str, Binding]:
        return {out: Binding(self.r.choice(tuple(BindingKind)), self.r.choice(TEXTS))
                for out in self.r.sample(("cpp", "wasm"), self.r.randrange(3))}

    def param(self) -> ParamDecl:
        return ParamDecl(self.r.choice((*LOCALS, "owned")), self.type(), self.r.random() < 0.3,
                         self.maybe(self.start))

    def local(self) -> LocalDecl:
        return LocalDecl(self.r.choice((*LOCALS, "named")), self.type(),
                         self.r.choice(tuple(LocalKind)))

    def field(self) -> FieldDecl:
        return FieldDecl(self.r.choice(LOCALS), self.type(), self.maybe(self.start))

    def start(self) -> Value:
        return self.value(2)

    def literal(self) -> Literal:
        return Literal(self.r.choice(VALUES), self.type())

    def type_params(self) -> tuple[TypeParam, ...]:
        self.scope = self.r.choice(TYPE_PARAMS)
        return tuple(TypeParam(n, self.r.choice(tuple(ParamKind)), self.maybe(self.type))
                     for n in self.scope)

    def native_function(self, params: int) -> NativeFunction:
        return NativeFunction(self.effects(params) if self.r.random() < 0.8 else Effects(),
                              self.bindings(), frozenset(
                                  k for k in range(params) if self.r.random() < 0.3))

    def function(self, id: FuncId) -> FunctionDecl:
        r = self.r
        type_params = self.type_params()
        params = self.some(self.param)
        if id.owner is not None:
            params = (ParamDecl("self", self.type(), r.random() < 0.3), *params)
        body = r.choice((lambda: None, lambda: self.native_function(len(params)),
                         *[lambda: self.body(3)] * 2))()
        f = FunctionDecl(id, params, self.type(), body, r.choice(tuple(FunctionKind)), type_params,
                         self.some(self.local) if isinstance(body, tuple) else (),
                         r.random() < 0.3, may_interrupt=r.random() < 0.5)
        if not isinstance(body, tuple) or r.random() < 0.3:
            return f
        lines = iter(range(10 ** 9))
        return number(f, lambda x: next(lines) // 3 if r.random() < 0.9 else None)

    def class_decl(self, id: ClassId) -> ClassDecl:
        r = self.r
        type_params = self.type_params()
        native = NativeClass(self.bindings(), r.random() < 0.4, r.random() < 0.4,
                             self.maybe(self.type))
        return ClassDecl(id, type_params, native if r.random() < 0.4 else self.some(self.field),
                         r.random() < 0.4,
                         self.maybe(lambda: tuple(n for n in self.scope if r.random() < 0.5)),
                         self.maybe(lambda: "a.b"))

    def protocol_decl(self, id: ClassId) -> ProtocolDecl:
        return ProtocolDecl(id, self.type_params(), self.some(self.cls))

    def builtin_decl(self) -> BuiltinDecl:
        return BuiltinDecl(ClassId(*self.r.choice(CLASSES)), self.type(), self.bindings())

    def program(self) -> Program:
        classes = tuple(self.class_decl(c) for c in self.classes if c not in self.protocols)
        protocols = tuple(self.protocol_decl(c) for c in self.classes if c in self.protocols)
        self.scope = ()
        globals_ = tuple(GlobalDecl(g, self.type(), self.r.random() < 0.5, self.bindings(),
                                    self.maybe(self.start))
                         for g in self.globals)
        functions = tuple(self.function(f) for f in self.funcs)
        modules = tuple(Module(m, self.maybe(lambda: self.r.choice(self.funcs))) for m in MODULES)
        return Program(modules, functions, classes, protocols, globals_,
                       self.r.choice(MODULES), self.some(self.builtin_decl))


def random_program(seed: int) -> Program:
    return Maker(seed).program()
