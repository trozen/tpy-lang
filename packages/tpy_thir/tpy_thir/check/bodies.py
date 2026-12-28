"""Checks what stands in a function: its statements and values."""

from __future__ import annotations

import struct
from collections import Counter

from ..model.decls import (
    AnyPath, Element, FunctionDecl, FunctionKind, LocalKind, ParamDecl, Path,
)
from ..model.nodes import (
    Block, Body, Borrow, Break, Call, Choose, Clear, Construct, Continue, Convert, Copy, Count,
    ExprStmt, Field, ForEach, FuncId, Global, If, Literal, Local, Logic, Move, Op, Place,
    Pointee, Read, Return, Stmt, Store, Use, Value, Walk, While, walk,
)
from ..model.types import (
    INTEGERS, NUMBERS, BigInt, Bool, Borrowed, Bytes, Char, ClassId, ClassType, FixedInt, Float,
    Ref, Str, Type, TypeVar, Unit, takes, target_of,
)
from ..queries.index import Index
from ..queries.operations import UNARY, can_give, checks_of, is_number
from ..queries.typing import Typing
from ..text.names import Names, type_text
from .rules import PARAM_KINDS, Problem


class FunctionBody:
    """One function. `value` checks a value with everything in it and gives its
    type, None when it has none because of a problem already reported."""

    def __init__(self, index: Index, names: Names, fn: FunctionDecl) -> None:
        self.index, self.names, self.fn = index, names, fn
        self.body = fn.statements
        self.typing = Typing(index, fn)
        self.out: list[Problem] = []
        self.loops = 0
        self.blocks = 0
        self.again = 0  # how many loops are around, those around a Block included
        self.finals: set[Global] = set()

    def run(self) -> list[Problem]:
        self.numbers()
        self.stmts(self.body)
        if isinstance(self.fn.body, tuple):
            self.hidden()
        return self.out

    def bad(self, rule: str, at: Value | Stmt | None, text: str) -> None:
        n = at.number if at is not None else None
        line = self.fn.lines.get(n) if n is not None else None
        self.out.append(Problem(rule, text, self.fn.id, n, line))

    def show(self, t: Type) -> str:
        return type_text(t, self.names)

    def fits(self, rule: str, at: Value | Stmt, what: str, t: Type | None,
             due: Type | None) -> None:
        """A reference may be used where a readonly one to the same is due."""
        if t is None or due is None or takes(due, t):
            return
        text = f"{what} is {self.show(t)}, {self.show(due)} is due"
        if isinstance(t, Ref) and t.target == due or isinstance(due, Ref) and due.target == t:
            rule = "reference"
        self.bad(rule, at, text)

    # ------------------------------------------------------- whole function

    def numbers(self) -> None:
        found = Counter(x.number for x in walk(self.body) if isinstance(x, (Value, Stmt)))
        for n, times in found.items():
            if n is not None and times > 1:
                self.bad("numbers", None, f"number {n} is used twice")
            if n is not None and n < 0:
                self.bad("numbers", None, f"number {n} is negative")
        if None in found and len(found) > 1:
            self.bad("numbers", None, "some values or statements have no number")
        for n in self.fn.lines:
            if n not in found:
                self.bad("numbers", None, f"a line is given for number {n}, which is not used")

    def hidden(self) -> None:
        stores: Counter[str] = Counter()
        for x in walk(self.body):
            if isinstance(x, Store) and isinstance(x.place, Local):
                stores[x.place.name] += 1
            elif isinstance(x, ForEach):
                stores[x.local.name] += 1
        for v in self.fn.locals:
            flag, times = v.kind is LocalKind.FLAG, stores[v.name]
            if flag and v.type != Bool():
                self.bad("hidden", None, f"flag {v.name} is {self.show(v.type)}, no bool")
            if v.kind is not LocalKind.NAMED and times != 1 and not (flag and times):
                self.bad("hidden", None, f"hidden local {v.name} is stored {times} times")

    # ----------------------------------------------------------- statements

    def stmts(self, body: Body) -> None:
        for s in body:
            self.stmt(s)

    def loop(self, body: Body) -> None:
        self.loops += 1
        self.again += 1
        self.stmts(body)
        self.again -= 1
        self.loops -= 1

    def condition(self, v: Value) -> None:
        t = self.value(v)
        if t is not None and t != Bool():
            self.bad("condition", v, f"a bool is due, not {self.show(t)}")

    def stmt(self, s: Stmt) -> None:
        if isinstance(s, Store):
            t = self.value(s.value)
            self.fits("store", s, "the value", t, self.place(s.place, s))
            self.changeable(s.place, s)
            g = _whole(s.place)
            if isinstance(g, Global) and g in self.index.finals:
                self.final(s, g)
        elif isinstance(s, Clear):
            self.local(s.local, s)
        elif isinstance(s, ExprStmt):
            self.value(s.value)
        elif isinstance(s, If):
            self.condition(s.cond)
            self.stmts(s.then)
            self.stmts(s.orelse)
        elif isinstance(s, While):
            self.again += 1
            self.condition(s.cond)
            self.again -= 1
            self.loop(s.body)
        elif isinstance(s, ForEach):
            target = self.local(s.local, s)
            if isinstance(s.source, Walk):
                self.walk(s, s.source, target)
            else:
                self.count(s, s.source, target)
            self.loop(s.body)
        elif isinstance(s, (Break, Continue)):
            if not self.loops:
                self.bad("jump", s, "break or continue outside a loop")
        elif isinstance(s, Return):
            if self.blocks:
                self.bad("jump", s, "a return inside a Block")
            t = Unit() if s.value is None else self.value(s.value)
            self.fits("result", s, "the returned value", t, self.fn.result)
        else:
            raise TypeError(f"no statement: {s!r}")

    def final(self, s: Store, g: Global) -> None:
        module = next((m for m in self.index.program.modules if m.name == g.module), None)
        if module is None or module.code != self.fn.id:
            self.bad("final", s, f"{self.names.glob(g)} is final, this is not the code of its "
                                 "module")
        elif self.again or g in self.finals:
            self.bad("final", s, f"{self.names.glob(g)} is final, and may be stored twice")
        self.finals.add(g)

    def walk(self, s: ForEach, w: Walk, target: Type | None) -> None:
        t = self.value(w.value)
        first = self.step(s, w.iter, "__iter__", w.iter_args)
        second = self.step(s, w.next, "__next__", w.next_args)
        if t is None or first is None or second is None:
            return
        if isinstance(target_of(t), TypeVar):
            self.bad("supported", s, "a loop over a parameter that is declared with a protocol is "
                                     "not supported yet")
            return
        (it, iter_name), (step, step_name) = first, second
        self.fits("walk", s, f"what {iter_name} takes", t,
                  self.typing.in_call(it.params[0].type, it, w.iter_args))
        iterator = self.typing.in_call(it.result, it, w.iter_args)
        if not isinstance(iterator, Ref):
            iterator = Ref(iterator)  # the loop holds the iterator and lends it
        self.fits("walk", s, f"what {step_name} takes", iterator,
                  self.typing.in_call(step.params[0].type, step, w.next_args))
        if w.direct and isinstance(it.body, tuple):
            self.bad("walk", s, f"direct, but {iter_name} has a body")
        if w.direct and target_of(iterator) == target_of(t):
            self.bad("walk", s, f"direct, but {self.show(target_of(t))} is its own iterator")
        due = self.typing.in_call(step.result, step, w.next_args)
        if not takes(w.element, due):
            self.bad("walk", s, f"a step gives {self.show(due)}, not {self.show(w.element)}")
        elif _readonly(t) and _changeable(w.element):
            self.bad("walk", s, f"{self.show(w.element)} comes from something readonly")
        elif target is not None:
            self.use(s, w, target)

    def step(self, s: ForEach, id: FuncId, name: str,
             args: tuple[Type | int, ...]) -> tuple[FunctionDecl, str] | None:
        fn, shown = self.index.functions.get(id), self.names.func(id)
        if fn is None:
            self.bad("declared", s, f"no function {shown}")
        elif id.name != name or fn.kind is not FunctionKind.METHOD or len(fn.params) != 1:
            self.bad("walk", s, f"{shown} is no {name}")
        elif self.type_args(s, fn, args):
            return fn, shown
        return None

    def use(self, s: ForEach, w: Walk, target: Type) -> None:
        """What the local does with an element, against the types of both."""
        lent = w.element.target if isinstance(w.element, (Ref, Borrowed)) else None
        if w.use is Use.COPIES and lent == target:
            self.copied(target, "walk", s)
        elif not (w.use is Use.BORROWS and lent is not None and takes(target, w.element)
                  or w.use is Use.TAKES and lent is None and w.element == target):
            self.bad("walk", s, f"a step gives {self.show(w.element)}, {s.local.name} is "
                                f"{self.show(target)} and {w.use.value} it")

    def count(self, s: ForEach, c: Count, target: Type | None) -> None:
        for v in (c.start, c.stop, c.step):
            t = self.value(v)
            if t is not None and target is not None and t != target:
                self.bad("walk", v, f"{s.local.name} is {self.show(target)}, it counts "
                                    f"with {self.show(t)}")
        if target is not None and not isinstance(target, INTEGERS):
            self.bad("walk", s, f"{s.local.name} is {self.show(target)}, no whole number")

    # --------------------------------------------------------------- places

    def changeable(self, p: Place, at: Value | Stmt) -> None:
        if self.typing.readonly(p):
            self.bad("readonly", at, "the place is reached through a readonly reference")

    def local(self, p: Place, at: Stmt) -> Type | None:
        if not isinstance(p, Local):
            self.bad("declared", at, "a local is due, no other place")
            return None
        return self.place(p, at)

    def place(self, p: Place, at: Value | Stmt) -> Type | None:
        if isinstance(p, Local):
            if p.name not in self.typing.locals:
                self.bad("declared", at, f"no local {p.name}")
        elif isinstance(p, Global):
            if p not in self.index.globals:
                self.bad("declared", at, f"no global {self.names.glob(p)}")
        elif isinstance(p, Field):
            of = self.place(p.place, at)
            if of is not None and self.typing.place(p) is None:
                self.bad("declared", at, f"{self.show(of)} has no field {p.name}")
        elif isinstance(p, Pointee):
            t = self.value(p.value)
            if t is not None and not isinstance(t, Ref):
                self.bad("pointee", at, f"{self.show(t)} is no Ref")
        else:
            raise TypeError(f"no place: {p!r}")
        return self.typing.place(p)

    # --------------------------------------------------------------- values

    def value(self, v: Value) -> Type | None:
        if isinstance(v, Literal):
            return self.literal(v)
        if isinstance(v, Read):
            t = self.place(v.place, v)
            if t is not None and not self.typing.by_value(t):
                self.bad("read", v, f"{self.show(t)} is read, no value")
            return self.typing.value(v) if t is not None else None
        if isinstance(v, Move):
            t = self.place(v.place, v)
            self.changeable(v.place, v)
            g = _whole(v.place)
            if isinstance(g, Global) and g in self.index.finals:
                self.bad("final", v, f"{self.names.glob(g)} is final, and moved out")
            return self.typing.value(v) if t is not None else None
        if isinstance(v, Borrow):
            return self.typing.value(v) if self.place(v.place, v) is not None else None
        if isinstance(v, Copy):
            return self.copy(v)
        if isinstance(v, Op):
            return self.op(v)
        if isinstance(v, Convert):
            return self.convert(v)
        if isinstance(v, Logic):
            self.condition(v.a)
            self.condition(v.b)
            return Bool()
        if isinstance(v, Call):
            return self.call(v)
        if isinstance(v, Construct):
            return self.construct(v)
        if isinstance(v, Choose):
            self.condition(v.cond)
            a, b = self.value(v.a), self.value(v.b)
            if a is not None and b is not None and self.typing.value(v) is None:
                self.bad("choose", v, f"one side is {self.show(a)}, the other {self.show(b)}")
            return self.typing.value(v)
        if isinstance(v, Block):
            loops, self.loops = self.loops, 0
            self.blocks += 1
            self.stmts(v.body)
            t = self.value(v.value)
            self.blocks -= 1
            self.loops = loops
            return t
        raise TypeError(f"no value: {v!r}")

    def literal(self, v: Literal) -> Type:
        if not _is_one_of(v.value, v.type):
            self.bad("literal", v, f"{v.value!r} is no {self.show(v.type)}")
        return v.type

    def copy(self, v: Copy) -> Type | None:
        t = self.value(v.value)
        if t is None:
            return None
        if not isinstance(t, (Ref, Borrowed)):
            self.bad("reference" if self.index.is_object(t) else "copy", v,
                     f"a copy of {self.show(t)}, a Ref to an object is due")
        elif self.typing.by_value(t.target):
            self.bad("copy", v, f"{self.show(t.target)} is a value, it is read")
        else:
            self.copied(t.target, "copy", v)
        return self.typing.value(v)

    def copied(self, t: Type, rule: str, at: Value | Stmt) -> None:
        if isinstance(t, ClassType) and t.id in self.index.own_copy:
            self.bad(rule, at, f"{self.show(t)} is copied by its own __copy__, which is a call")
        elif not self.index.copyable(t):
            self.bad(rule, at, f"{self.show(t)}, or something it holds, cannot be copied")

    def op(self, v: Op) -> Type | None:
        ts = [self.value(a) for a in v.args]
        name = v.op.value
        want = 1 if v.op in UNARY else 2
        if len(ts) != want:
            self.bad("operation", v, f"{name} takes {want} operands, not {len(ts)}")
            return v.type
        known = [t for t in ts if t is not None]
        if len(known) != want:
            return v.type
        for c in sorted(c.value for c in v.checks - checks_of(v.op, known, v.type)):
            self.bad("operation", v, f"{name} has no check {c}")
        if not can_give(v.op, known, v.type):
            self.bad("operation", v, f"no {name} of {', '.join(map(self.show, known))} "
                                     f"giving {self.show(v.type)}")
        return v.type

    def convert(self, v: Convert) -> Type:
        t = self.value(v.value)
        if t is not None and not self.converts(t, v.type):
            self.bad("conversion", v, f"no conversion of {self.show(t)} to {self.show(v.type)}")
        elif v.checked and not isinstance(v.type, INTEGERS):
            self.bad("conversion", v, f"every such value is one of {self.show(v.type)}, nothing "
                                      "can be checked")
        return v.type

    def converts(self, t: Type, result: Type) -> bool:
        # An object is converted where it is, without a copy.
        at = t.target if isinstance(t, Ref) and self.index.is_object(t.target) else t
        if isinstance(result, Char):
            return isinstance(at, Char)  # a text may be longer than one
        family = self.family(at)
        return (is_number(t) and isinstance(result, NUMBERS)
                or family is not None and family == self.family(result))

    def family(self, t: Type) -> Type | None:
        """The built-in type that a `t` converts from and to."""
        if isinstance(t, ClassType):
            c = self.index.classes.get(t.id)
            return c.native.like if c is not None and c.native is not None else None
        if isinstance(t, (Str, Char)):
            return Str()
        return t if isinstance(t, Bytes) else None

    def call(self, v: Call) -> Type | None:
        ts = [self.value(a) for a in v.args]
        name = self.names.func(v.target.func)
        fn = self.index.functions.get(v.target.func)
        if fn is None:
            self.bad("declared", v, f"no function {name}")
            return v.type
        if ClassId(fn.id.module, fn.id.owner or "") in self.index.protocols:
            self.bad("supported", v, f"{name} is asked for by a protocol, a call of it is not "
                                     "supported yet")
            return v.type
        if v.target.new and fn.kind is not FunctionKind.INIT:
            self.bad("new", v, f"{name} is no constructor")
            return v.type
        if not self.type_args(v, fn, v.type_args):
            return v.type
        params = fn.params[1:] if v.target.new else fn.params
        if len(params) != len(ts):
            self.bad("argument count", v, f"{name} takes {len(params)} arguments, not {len(ts)}")
        else:
            callee = Typing(self.index, fn)
            for p, a, t in zip(params, v.args, ts):
                self.fits("argument type", a, f"{p.name} of {name}", t,
                          self.typing.in_call(p.type, fn, v.type_args))
                if _readonly(t) and callee.given_whole(p) is not None:
                    self.bad("readonly", a, f"{p.name} of {name} may be changed")
            if fn.kind is FunctionKind.INIT and not v.target.new and ts and _readonly(ts[0]):
                self.bad("readonly", v.args[0], f"{name} initializes something readonly")
            self.elements(v, name, params, callee)
            self.order(v, name)
            self.gives(v, name, fn, ts)
        return v.type

    def type_args(self, at: Value | Stmt, fn: FunctionDecl, args: tuple[Type | int, ...]) -> bool:
        name = self.names.func(fn.id)
        if len(args) != len(fn.type_params):
            self.bad("type arguments", at, f"{name} takes {len(fn.type_params)} type arguments, "
                                           f"not {len(args)}")
            return False
        for p, a in zip(fn.type_params, args):
            if not self.typing.may_be_given(a, p.kind):
                self.bad("type arguments", at, f"{p.name} of {name} is due "
                                               f"{PARAM_KINDS[p.kind]}")
                return False
        return True

    def elements(self, v: Call, name: str, params: tuple[ParamDecl, ...],
                 callee: Typing) -> None:
        said = [k for k, _ in v.elements]
        wanted = [k for k, p in enumerate(params) if callee.wants_elements(p)]
        for k in wanted:
            if k not in said:
                self.bad("handed over", v.args[k], f"{params[k].name} of {name} wants elements, "
                                                   "and nothing says what happens to them")
        if said != sorted(set(said)) or not set(said) <= set(wanted):
            self.bad("handed over", v, f"{name} wants no such elements")

    def order(self, v: Call, name: str) -> None:
        plain = list(range(len(v.args)))
        if v.order is not None and sorted(v.order) != plain:
            self.bad("order", v, f"the arguments of {name} do not run once each")
        elif v.order is not None and list(v.order) == plain:
            self.bad("order", v, f"the arguments of {name} run in the order of its parameters, "
                                 "which is not said")

    def gives(self, v: Call, name: str, fn: FunctionDecl, ts: list[Type | None]) -> None:
        due = self.typing.declared(v)
        if due is not None and not takes(v.type, due):
            self.bad("call", v, f"{name} gives {self.show(due)}, not {self.show(v.type)}")
        elif _changeable(v.type) and any(
                self.through_readonly(p, ts)
                for p in (fn.native.effects.result_from if fn.native is not None else ())):
            self.bad("call", v, f"{self.show(v.type)} comes from something readonly")

    def through_readonly(self, p: Path | AnyPath, ts: list[Type | None]) -> bool:
        """Whether anything on the way there is readonly, as far as the types of
        the arguments and the declarations say it."""
        t: Type | None = None
        if isinstance(p, AnyPath):
            t = self.index.own_type(p.owner)
        elif isinstance(p.root, Global):
            t = self.index.globals.get(p.root)
        elif isinstance(p.root, int) and 0 <= p.root < len(ts):
            t = ts[p.root]
        for s in (p.step,) if isinstance(p, AnyPath) else p.steps:
            of = target_of(t) if t is not None else None
            if t is None or _readonly(t) or not isinstance(of, ClassType):
                break
            t = self.index.element(of) if isinstance(s, Element) else self.typing.field_type(of, s)
        return _readonly(t)

    def construct(self, v: Construct) -> Type | None:
        ts = [self.value(a) for a in v.args]
        c = self.index.classes.get(v.type.id) if isinstance(v.type, ClassType) else None
        if not isinstance(v.type, ClassType):
            self.bad("elements", v, f"{self.show(v.type)} is not made from parts")
            return v.type
        if v.type.id in self.index.protocols:
            self.bad("elements", v, f"{self.show(v.type)} is a protocol")
            return v.type
        if c is None or len(c.type_params) != len(v.type.args):
            return v.type  # reported with the declarations
        due: list[Type | None]
        if c.native is not None and c.native.fixed_array:
            if len(v.type.args) != 2:
                return v.type  # reported with the declarations
            element, length = v.type.args
            if len(ts) != length:
                self.bad("elements", v, f"{len(ts)} elements for {self.show(v.type)}")
                return v.type
            due = [element if isinstance(element, Type) else None] * len(ts)
        elif c.native is not None:
            self.bad("elements", v, f"the fields of {self.show(v.type)} are not known")
            return v.type
        else:
            fields = c.known_fields
            if len(ts) != len(fields):
                self.bad("elements", v, f"{len(ts)} values for the {len(fields)} fields "
                                        f"of {self.show(v.type)}")
                return v.type
            due = [self.typing.field_type(v.type, f.name) for f in fields]
        for a, t, d in zip(v.args, ts, due):
            self.fits("elements", a, "the element", t, d)
        return v.type


def _whole(p: Place) -> Place:
    """The place itself, where `p` is what a reference made on the spot refers to."""
    while isinstance(p, Pointee) and isinstance(p.value, Borrow):
        p = p.value.place
    return p


def _readonly(t: Type | None) -> bool:
    return isinstance(t, (Ref, Borrowed)) and t.readonly


def _changeable(t: Type) -> bool:
    return isinstance(t, (Ref, Borrowed)) and not t.readonly


def _is_float32(v: float) -> bool:
    try:
        [found] = struct.unpack("<f", struct.pack("<f", v))
    except OverflowError:
        return False
    return found == v or v != v


def _is_one_of(value: object, t: Type) -> bool:
    if isinstance(t, Bool):
        return isinstance(value, bool)
    if isinstance(t, Unit):
        return value is None
    if isinstance(t, Str):
        return isinstance(value, str)
    if isinstance(t, Char):
        return isinstance(value, str) and len(value) == 1 and value.isascii()
    if isinstance(t, Bytes):
        return isinstance(value, bytes)
    if isinstance(t, Float):
        return isinstance(value, float) and (t.bits != 32 or _is_float32(value))
    if isinstance(value, bool) or not isinstance(value, int):
        return False
    if isinstance(t, FixedInt) and t.bits < 1:
        return True  # reported as a type
    if isinstance(t, FixedInt):
        low = -(1 << t.bits - 1) if t.signed else 0
        return low <= value < low + (1 << t.bits)
    return isinstance(t, BigInt)
