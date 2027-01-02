"""Checks functions, their parameters and classes: what they declare."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence

from ..model.decls import (
    SELF, AnyPath, Argument, Binding, BuiltinDecl, ClassDecl, Element, FieldDecl, FunctionDecl,
    FunctionKind, LocalDecl, ParamDecl, ParamKind, Path, Program, ProtocolDecl, Result, Step,
    TypeParam,
)
from ..model.nodes import (
    Call, Construct, Convert, ForEach, FuncId, Global, Literal, Op, Stmt, Value, Walk, walk,
)
from ..model.types import (
    INTEGERS, NUMBERS, Bool, Borrowed, Bytes, Char, ClassId, ClassType, FixedInt, Float, Ref, Str,
    Type, TypeVar, Unit, target_of,
)
from ..queries.index import Index, globals_in, is_start_value
from ..queries.typing import Typing
from ..text.names import Names, class_ids, type_text
from .bodies import FunctionBody
from .rules import PARAM_KINDS, Problem, repeated


class Declarations:
    def __init__(self, program: Program, index: Index, names: Names) -> None:
        self.program, self.index, self.names = program, index, names
        self.out: list[Problem] = []
        self.where: FuncId | None = None
        self.at: tuple[int | None, int | None] = (None, None)  # the node and its line
        self.typing = Typing(index, None)

    def bad(self, rule: str, text: str) -> None:
        n, line = self.at
        self.out.append(Problem(rule, text, self.where, n, line))

    def run(self) -> list[Problem]:
        p = self.program
        modules = {m.name for m in p.modules}
        classes = [*class_ids(p), *(b.id for b in p.builtins)]
        for kind, ids in (("module", [m.name for m in p.modules]),
                          ("function", [f.id for f in p.functions]),
                          ("class", classes),
                          ("global", [g.place for g in p.globals])):
            for twice in repeated(ids):
                self.bad("declared", f"{kind} {self.named(twice)} is declared twice")
        for t in repeated([b.type for b in p.builtins]):
            assert isinstance(t, Type)
            self.bad("declared", f"two classes are {type_text(t, self.names)}")
        self.identifiers(*modules, dotted=True)
        for name in dict.fromkeys([p.entry, *(f.id.module for f in p.functions),
                                   *(c.module for c in classes),
                                   *(g.place.module for g in p.globals)]):
            if name not in modules:
                self.bad("declared", f"no module {name}")
        for m in p.modules:
            self.func(m.code)
            code = self.index.functions.get(m.code) if m.code is not None else None
            if code is not None and (code.id.module, code.id.owner, code.params, code.type_params,
                                     code.result) != (m.name, None, (), (), Unit()):
                self.bad("declaration", f"{self.names.func(code.id)} is no code of module {m.name}")
        for g in p.globals:
            self.identifiers(g.place.name)
            if g.place.owner is not None:
                owner = ClassId(g.place.module, g.place.owner)
                if owner not in self.index.classes:
                    self.bad("declared", f"no class {self.names.cls(owner)}")
            name = self.names.glob(g.place)
            if g.value is None:
                if g.place.owner is not None and not g.bindings:
                    self.bad("start value", f"{name} is a variable of a class, which has a value "
                                            "from the start")
            elif g.bindings:
                self.bad("start value", f"{name} has its value from what provides it")
            elif g.place.owner is None and not g.final:
                self.bad("start value", f"{name} is a variable of a module, whose code stores "
                                        "what it starts with")
            self.type(g.type)
            self.start_value(name, g.type, g.value, self.index.started.__contains__)
            self.bindings(g.bindings)
            if g.place in self.index.start_circles:
                self.bad("start value", f"what {name} starts with leads back to itself")
        for c in p.classes:
            self.cls(c)
        for q in p.protocols:
            self.protocol(q)
        for b in p.builtins:
            self.builtin(b)
        for f in p.functions:
            self.function(f)
        # A type is written many times.
        return list(dict.fromkeys(self.out))

    def named(self, x: object) -> str:
        return (self.names.func(x) if isinstance(x, FuncId) else
                self.names.cls(x) if isinstance(x, ClassId) else
                self.names.glob(x) if isinstance(x, Global) else str(x))

    def identifiers(self, *names: str, dotted: bool = False) -> None:
        for name in names:
            if not all(n.isidentifier() for n in (name.split(".") if dotted else [name])):
                self.bad("declared", f"{name!r} is no name")

    def func(self, id: FuncId | None) -> None:
        if id is not None and id not in self.index.functions:
            self.bad("declared", f"no function {self.names.func(id)}")

    def variables(self, vs: Sequence[ParamDecl | LocalDecl | FieldDecl]) -> None:
        for twice in repeated(v.name for v in vs):
            self.bad("declared", f"{twice} is declared twice")
        self.identifiers(*(v.name for v in vs))
        for v in vs:
            self.type(v.type)

    def type_params(self, params: tuple[TypeParam, ...], f: FunctionDecl | None = None) -> None:
        self.typing = Typing(self.index, f, params)
        names = [p.name for p in params]
        inside = f is not None and f.id.owner is not None \
            and ClassId(f.id.module, f.id.owner) in self.index.protocols
        for twice in repeated([*names, *([SELF.name] if inside else [])]):
            self.bad("declared", f"type parameter {twice} is declared twice")
        self.identifiers(*names)
        bounds = {p.name: p.bound for p in params if p.bound is not None}
        for p in params:
            if p.bound is None:
                continue
            self.type(p.bound)
            if isinstance(p.bound, (Ref, Borrowed)) or p.kind is ParamKind.NUMBER:
                self.bad("declaration", f"{p.name}, {PARAM_KINDS[p.kind]}, has the bound "
                                        f"{type_text(p.bound, self.names)}")
            at: Type | None = p.bound
            for _ in bounds:
                at = bounds.get(at.name) if isinstance(at, TypeVar) else None
            if at is not None:
                self.bad("declaration", f"the bound of {p.name} leads back to itself")

    def bindings(self, bs: Mapping[str, Binding]) -> None:
        self.identifiers(*bs)

    def cls(self, c: ClassDecl) -> None:
        name = self.names.cls(c.id)
        if c.id in self.index.in_itself:
            # An object is a part of the one around it, so none is inside another of its class.
            self.bad("declaration", f"{name} contains itself")
        self.identifiers(c.id.name, *([c.home] if c.home is not None else []), dotted=True)
        self.type_params(c.type_params)
        self.variables(c.known_fields)
        for v in c.known_fields:
            self.start_value(v.name, v.type, v.default, self.index.is_constant)
        native = c.native
        if native is not None:
            self.bindings(native.bindings)
            if native.fixed_array and [p.kind is ParamKind.NUMBER for p in c.type_params] \
                    != [False, True]:
                self.bad("declaration", f"{name} is made from its elements, and its type "
                                        "parameters are not a type and a length")
            if native.like not in (None, Str(), Bytes()):
                self.bad("declaration", f"{name} is like neither a str nor bytes")
        if c.value and self.index.known_at_end(ClassType(c.id)):
            self.bad("end", f"{name} is a value type, and __del__ runs where an object of it ends")
        elif c.copyable is not None and c.id not in self.index.own_copy and (
                c.id in self.index.enders or any(
                    self.index.known_at_end(f.type) and not self.index.copyable(f.type)
                    for f in c.known_fields)):
            # The end of each copy would run it once more, for something that was made once.
            self.bad("end", f"{name} can be copied, and __del__ runs where an object of it ends")
        for p in c.copyable or ():
            if p not in self.typing.kinds:
                self.bad("declared", f"no type parameter {p}")

    def start_value(self, name: str, t: Type, value: Value | None,
                    may_read: Callable[[Global], bool]) -> None:
        if value is None:
            return
        if not is_start_value(self.index, value):
            self.bad("start value", f"{name} starts with something that has to run")
            return
        if any(isinstance(n, Value) and n.number is not None for n in walk(value)):
            self.bad("numbers", f"what {name} starts with is part of no function, and has a number")
        for n in walk(value):
            if isinstance(n, Value):
                self.node(n)
        body = FunctionBody(self.index, self.names, None)
        found = body.value(value)
        self.out += body.out
        if found is not None and found != t:
            self.bad("start value", f"{name} is {type_text(t, self.names)}, and starts with "
                                    f"something of the type {type_text(found, self.names)}")
        for g in globals_in(value):
            if g in self.index.globals and not may_read(g):
                self.bad("start value", f"{name} starts with {self.names.glob(g)}, which "
                         + ("may have another value by then" if g in self.index.started else
                            "has no value before the code of its module runs"))

    def builtin(self, b: BuiltinDecl) -> None:
        self.identifiers(b.id.name, dotted=True)
        self.bindings(b.bindings)
        if isinstance(b.type, (*NUMBERS, Bool, Char, Str, Bytes)):
            self.type(b.type)
        else:
            self.bad("declaration", f"{self.names.cls(b.id)} is {type_text(b.type, self.names)}, "
                                    "which is no built-in type")

    def protocol(self, p: ProtocolDecl) -> None:
        name = self.names.cls(p.id)
        self.identifiers(p.id.name, dotted=True)
        self.type_params(p.type_params)
        for t in p.extends:
            self.type(t)
            if t.id in self.index.classes:
                self.bad("declaration", f"{name} extends {self.names.cls(t.id)}, which is no "
                                        "protocol")
        above: set[ClassId] = set()
        todo = [t.id for t in p.extends]
        while todo:
            c = todo.pop()
            if c not in above:
                above.add(c)
                q = self.index.protocols.get(c)
                todo += [t.id for t in q.extends] if q is not None else []
        if p.id in above:
            self.bad("declaration", f"{name} extends itself")

    def function(self, f: FunctionDecl) -> None:
        self.where = f.id
        self.identifiers(f.id.name)
        if f.id.overload < 0:
            self.bad("declaration", f"no overload has the number {f.id.overload}")
        self.type_params(f.type_params, f)
        self.variables((*f.params, *f.locals))
        if f.locals and not isinstance(f.body, tuple):
            self.bad("declaration", "locals without a body")
        if f.kind is FunctionKind.INIT and f.id.name != "__init__":
            self.bad("declaration", f"a constructor with the name {f.id.name}")
        for p in f.params:
            # A `T` may be taken over, or be a reference that is only lent.
            lent = isinstance(p.type, (Ref, Borrowed))
            if p.owned and lent or self.index.is_object(p.type) and not p.owned:
                self.bad("declaration", f"{p.name} {'takes' if p.owned else 'does not take'} "
                                        f"{type_text(p.type, self.names)} over")
            self.start_value(p.name, p.type, p.default, self.index.is_constant)
        self.type(f.result)
        self.signature(f)
        if f.native is not None:
            self.bindings(f.native.bindings)
            e = f.native.effects
            for path in (*e.reads, *e.result_from, *(p for p, _ in e.writes),
                         *(p for pair in e.keeps for p in pair)):
                self.path(path, f)
            for k in sorted(f.native.adopts):
                self.param(k, f)
        for x in walk(f.statements):
            if isinstance(x, (Value, Stmt)):
                if x.number is not None:
                    self.at = (x.number, f.lines.get(x.number))
                self.node(x)
            self.at = (None, None)
        self.where = None

    def node(self, x: Value | Stmt) -> None:
        """The types that are written at a node."""
        written: tuple[Type | int | None, ...] = ()
        if isinstance(x, (Literal, Op, Convert, Construct)):
            written = (x.type,)
        elif isinstance(x, Call):
            if self.index.is_end(x.target.func):
                self.bad("end", f"a call of {self.names.func(x.target.func)}")
            written = (x.type, *self.not_numbers(x.type_args))
        elif isinstance(x, ForEach) and isinstance(x.source, Walk):
            written = (x.source.element, *self.not_numbers(x.source.iter_args),
                       *self.not_numbers(x.source.next_args))
        for t in written:
            if isinstance(t, Type):
                self.type(t)

    def signature(self, f: FunctionDecl) -> None:
        """A function of a class or protocol, against that."""
        if f.id.owner is None:
            if f.kind is not FunctionKind.FUNCTION:
                self.bad("declaration", f"a {f.kind.value} of no class")
            return
        owner = ClassId(f.id.module, f.id.owner)
        due = self.index.own_type(owner)
        if due is None:
            self.bad("declared", f"no class {self.names.cls(owner)}")
            return
        if owner in self.index.protocols and f.body is not None:
            self.bad("declaration", "a function that a protocol asks for has a body")
        if self.index.is_end(f.id):
            if self.index.enders[owner] != f.id:
                self.bad("end", f"a second __del__ of {self.names.cls(owner)}")
            if (f.kind, len(f.params), f.result) != (FunctionKind.METHOD, 1, Unit()) \
                    or not isinstance(f.params[0].type, Ref):
                self.bad("end", "__del__ is a method that takes only a reference to the object, "
                                "and gives nothing")
        if f.kind is FunctionKind.FUNCTION:
            return
        if not f.params:
            self.bad("declaration", f"a {f.kind.value} without self")
            return
        me = f.params[0].type
        new = target_of(me)
        # A method may be for some type arguments only, a constructor is for all.
        if f.kind is FunctionKind.METHOD and isinstance(new, ClassType) \
                and isinstance(due, ClassType):
            due = ClassType(due.id, new.args)
        if new != due:
            self.bad("declaration", f"self is {type_text(new, self.names)}, not an object of "
                                    f"{self.names.cls(owner)}")
        elif f.kind is FunctionKind.INIT and not (isinstance(me, Ref) and f.result == Unit()):
            self.bad("declaration", "a constructor is given a reference to the new object, and "
                                    "returns nothing")

    def path(self, p: Path | AnyPath, f: FunctionDecl) -> None:
        """Every step has to be there: what it leads to is a type, or None where
        the declarations do not say it."""
        at: Type | None
        steps: tuple[Step, ...]
        if isinstance(p, AnyPath):
            if p.owner not in self.index.classes:
                self.bad("declared", f"no class {self.names.cls(p.owner)}")
                return
            at, steps = self.index.own_type(p.owner), (p.step,)
        else:
            steps = p.steps
            if isinstance(p.root, Result):
                at = f.result
            elif isinstance(p.root, Global):
                at = self.index.globals.get(p.root)
                if at is None:
                    self.bad("declared", f"no global {self.names.glob(p.root)}")
                    return
            elif self.param(p.root, f):
                at = f.params[p.root].type
            else:
                return
        for s in steps:
            of = target_of(at) if at is not None else None
            if isinstance(s, Element):
                if isinstance(of, (*NUMBERS, Bool, Char, Unit)):
                    self.bad("declared", f"{type_text(of, self.names)} has no elements")
                    return
                at = self.index.element(of)
                if isinstance(s.index, Argument) and self.param(s.index.number, f) \
                        and not isinstance(f.params[s.index.number].type, INTEGERS):
                    self.bad("declaration", f"{f.params[s.index.number].name} is no whole number, "
                                            "and names no element")
                continue
            at = self.typing.field_type(of, s) if isinstance(of, ClassType) else None
            if at is None:
                what = type_text(of, self.names) if of is not None else "what is not known"
                self.bad("declared", f"{what} has no field {s}")
                return

    def param(self, number: int, f: FunctionDecl) -> bool:
        if 0 <= number < len(f.params):
            return True
        self.bad("declared", f"no parameter number {number}")
        return False

    def not_numbers(self, args: tuple[Type | int, ...]) -> list[Type]:
        """The types among type arguments: a number, and what stands for one, is
        looked at where it is used."""
        return [a for a in args if isinstance(a, Type) and not (
            isinstance(a, TypeVar) and self.typing.kinds.get(a.name) is ParamKind.NUMBER)]

    def type(self, t: Type) -> None:
        if isinstance(t, FixedInt) and t.bits not in (8, 16, 32, 64) \
                or isinstance(t, Float) and t.bits not in (32, 64):
            self.bad("type", f"no number has {t.bits} bits")
        elif isinstance(t, TypeVar):
            if t.name not in self.typing.kinds:
                self.bad("declared", f"no type parameter {t.name}")
            elif self.typing.kinds[t.name] is ParamKind.NUMBER:
                self.bad("type", f"{t.name} is a number")
        elif isinstance(t, (Ref, Borrowed)):
            self.type(t.target)
            if isinstance(t, Borrowed) and not isinstance(t.target, TypeVar):
                self.bad("type", f"{type_text(t.target, self.names)} is known, and lent as a "
                                 "value or as a Ref")
        elif isinstance(t, ClassType):
            c = self.index.classes.get(t.id) or self.index.protocols.get(t.id)
            if c is None:
                self.bad("declared", f"no class {self.names.cls(t.id)}")
            elif len(c.type_params) != len(t.args):
                self.bad("type arguments", f"{self.names.cls(t.id)} takes {len(c.type_params)} "
                                           f"type arguments, not {len(t.args)}")
            else:
                for p, a in zip(c.type_params, t.args):
                    if not self.typing.may_be_given(a, p.kind):
                        self.bad("type arguments", f"{p.name} of {type_text(t, self.names)} "
                                                   f"is due {PARAM_KINDS[p.kind]}")
            for a in self.not_numbers(t.args):
                self.type(a)
