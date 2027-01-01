"""Statements, and a body as a whole."""

from __future__ import annotations

from collections.abc import Callable, Collection, Iterable, Iterator, Sequence
from dataclasses import dataclass, replace

from tpy_thir import (
    Block, Bool, Break, ClassType, Continue, Count, ExprStmt, Field, ForEach, FunctionDecl, Global,
    If, Literal, Local, LocalDecl, Place, Pointee, Read, Ref, Return, Stmt, Store, Type, Unit,
    Value, While, always_fits, is_start_value, number, target_of,
)

from .. import sema
from ..constants import literal_of
from ..errors import NotSupported, Unlowered
from .values import Names, Values, by_name


@dataclass(frozen=True)
class Lowered:
    """A function with its body, numbered; or with `problems` what of it has no
    THIR, and then the body is not whole."""
    function: FunctionDecl
    problems: tuple[Unlowered, ...]


def lower_body(code: sema.Code, decl: FunctionDecl, names: Names) -> Lowered:
    """`decl` with the statements of `code`."""
    problems: list[Unlowered] = []
    found, wrong = variables(code, code.locals - {p.name for p in decl.params})
    problems += wrong.values()
    try:
        for n in _objects(code, found):
            found[n] = target_of(found[n])
    except Unlowered as e:
        problems.append(e)
    untyped = names.untyped | {Local(n) for n in wrong}
    decl = replace(decl, locals=tuple(LocalDecl(n, t) for n, t in found.items()))
    values = Values(code, names, decl, untyped)
    body = _Statements(values, decl, problems).body(code.statements)
    decl = replace(decl, body=body, locals=(*decl.locals, *values.hidden))
    return Lowered(number(decl, lambda n: values.lines.get(id(n), (n, None))[1]), tuple(problems))


def lower_start(code: sema.Code, e: sema.syntax.TpyExpr, want: Type, names: Names,
                line: int | None) -> Value:
    """What a variable, a field or a parameter of the type `want` starts with. It gets the nodes
    that `e` has in a body; a default only names a constant that always fits, as any other would
    be converted wherever it is left out, and is its value otherwise."""
    values = Values(code, names, None, names.untyped)
    judged = sema.judged(e)
    if judged is not None:
        named, value = judged
        constant = sema.global_of(code, named, names.index.finals) if named is not None else None
        t = names.index.globals[constant] if constant is not None else None
        if named is None or t is not None and t != want and not always_fits(t, want):
            if not isinstance(value, (int, float, str, bytes)):
                raise NotSupported(line, "a default that is no constant")
            return literal_of(value, want, line)
        e = named
    found = values.into(values.value(e), want, line)
    if not is_start_value(names.index, found):
        raise NotSupported(line, "a start value that runs code")
    return found


def lower_made(code: sema.Code, decl: FunctionDecl, names: Names,
               line_of: Callable[[str], int | None]) -> Lowered:
    """The constructor `decl` of a class in the module with this code that declares none: each
    object in a new one is new, too, made from nothing. `line_of`: where a field is
    declared."""
    me = decl.params[0]
    assert isinstance(me.type, Ref) and isinstance(me.type.target, ClassType)
    values = Values(code, names, decl, names.untyped)
    problems: list[Unlowered] = []
    body: list[Stmt] = []
    for f in names.index.classes[me.type.target.id].known_fields:
        if isinstance(f.type, ClassType):
            line = line_of(f.name)
            try:
                body.append(values.at(line, Store(
                    values.at(line, Field(Pointee(Read(Local(me.name))), f.name)),
                    values.new(f.type.id, line))))
            except Unlowered as e:
                problems.append(e)
    return Lowered(number(replace(decl, body=tuple(body)),
                          lambda n: values.lines.get(id(n), (n, None))[1]), tuple(problems))


def variables(code: sema.Code, names: Collection[str]
              ) -> tuple[dict[str, Type], dict[str, Unlowered]]:
    """Those of `names` that a body binds, each with its type, and why others have none."""
    out: dict[str, Type] = {}
    problems: dict[str, Unlowered] = {}
    for s, line in declared(code.statements):
        name = sema.syntax.bound_name(s)
        if name not in names:
            continue
        try:
            t = sema.body_type(code, sema.variable_type(code, s), line)
            if isinstance(t, Unit):
                raise NotSupported(line, "a variable without a value (None)")
            known = out.get(name)
            if isinstance(t, Ref) and isinstance(known, Ref) and t.target == known.target:
                # Nothing may be changed by a name that something readonly is stored in.
                out[name] = Ref(t.target, t.readonly or known.readonly)
            elif out.setdefault(name, t) != t and sema.says_type(code, s):
                raise NotSupported(line, f"a variable of two types, {name},")
        except Unlowered as e:
            problems.setdefault(name, e)
    return out, problems


def _objects(code: sema.Code, types: dict[str, Type]) -> list[str]:
    """Of the variables of a function that name objects those that are the object: the name is
    stored once, and what is stored is a new object or a copy. Any other name refers to an
    object that has a place of its own."""
    stores: dict[str, list[sema.syntax.TpyVarDecl]] = {}
    for s, _ in declared(code.statements):
        if isinstance(s, sema.syntax.TpyVarDecl) and s.init is not None \
                and isinstance(types.get(s.name), Ref):
            stores.setdefault(s.name, []).append(s)
    return [name for name, [first, *more] in stores.items() if not more
            and sema.taken(code, first, "init", None) in (sema.Answer.NEW, sema.Answer.COPIED)]


def declared(body: Sequence[sema.syntax.TpyStmt]
             ) -> Iterator[tuple[sema.syntax.TpyVarDecl | sema.syntax.TpyForEach, int | None]]:
    """What gives a variable its type, a loop among them, with their lines. One that sema
    puts before a statement that binds the variable in several places has none of its own: it
    is that statement's."""
    lines: list[int | None] = []
    for s in reversed(body):
        lines.append(sema.syntax.line_of(s) or (lines[-1] if lines else None))
    for s, line in zip(body, reversed(lines)):
        if isinstance(s, sema.syntax.TpyVarDecl):
            yield s, line
        elif isinstance(s, sema.syntax.TpyIf):
            yield from declared((*s.then_body, *s.else_body))
        elif isinstance(s, (sema.syntax.TpyWhile, sema.syntax.TpyBlock)):
            yield from declared(s.body)
        elif isinstance(s, sema.syntax.TpyForEach):
            yield s, line
            yield from declared(s.body)


@dataclass
class _Statements:
    """Lowers the statements of one body. One that has no THIR is noted, and the
    next one is looked at."""
    values: Values
    decl: FunctionDecl
    problems: list[Unlowered]

    def __post_init__(self) -> None:
        # The parameters that are an object, not a reference to one.
        self.owned = {Local(p.name) for p in self.decl.params
                      if isinstance(p.type, ClassType)}

    def body(self, statements: Iterable[sema.syntax.TpyStmt]) -> tuple[Stmt, ...]:
        out: list[Stmt] = []
        for s in statements:
            line = sema.syntax.line_of(s)
            try:
                out += [self.values.at(line, x) for x in self._statement(s, line)]
            except Unlowered as e:
                self.problems.append(e)
        return tuple(out)

    def _statement(self, s: sema.syntax.TpyStmt, line: int | None) -> Iterator[Stmt]:
        syntax, values = sema.syntax, self.values
        if isinstance(s, (syntax.TpyPassStmt, syntax.TpyGlobal)):
            return
        if isinstance(s, syntax.TpyImport):
            self._import(s, line)
        elif isinstance(s, syntax.TpyExprStmt):
            if not syntax.is_constant(s.expr):
                yield ExprStmt(values.value(s.expr))
        elif isinstance(s, syntax.TpyVarDecl):
            values.written(s.name, line)
            if s.is_final and values.code.function is None and values.names.is_constant(
                    Global(values.code.module, None, s.name)):
                return  # It has its value before any code runs.
            # Where an object is kept that the name is given is decided after the lowering here.
            syntax.only(s, "name", "type", "init", "rebind_storage")
            if s.init is None:
                return
            init = values.value(s.init)
            if values.meant(s.name) not in values.untyped:
                yield self._store(s.name, init, line,
                                  lambda: sema.taken(values.code, s, "init", None))
        elif isinstance(s, syntax.TpyAssign):
            syntax.only(s, "target", "value")
            if not isinstance(s.target, (syntax.TpyFieldAccess, syntax.TpySubscript)):
                raise NotSupported(line, syntax.shown(s))
            value = values.value(s.value)
            if isinstance(s.target, syntax.TpySubscript):
                yield ExprStmt(values.set_element(
                    s.target, value, lambda: sema.taken(values.code, s, "value", None)))
                return
            variable = values.variable(s.target)
            if variable is not None:
                place, first = variable
                if first is not None:
                    # The value runs before what the variable is looked up by.
                    held = values.hidden_store(values.due(
                        value, values.place_type(place, line), line), line)
                    yield held
                    yield ExprStmt(first)
                    value = values.at(line, Read(held.place))
                yield self._store_at(place, value, line)
                return
            place = values.field(s.target)
            yield self._store_at(place, value, line,
                                 lambda: sema.taken(values.code, s, "value", None))
        elif isinstance(s, syntax.TpyAugAssign):
            syntax.only(s, "target", "op", "value", "resolved_binop", "stored_value", "hold_parts")
            if isinstance(s.target, syntax.TpyName):
                values.written(s.target.name, line)
            if isinstance(s.target, syntax.TpySubscript):
                yield from values.change_element(s, s.target)
                return
            target: Place | None = None
            variable = values.variable(s.target)
            if variable is not None:
                target, first = variable
                if first is not None:
                    yield ExprStmt(first)
            elif isinstance(s.target, syntax.TpyFieldAccess):
                target = values.field(s.target)
                if not by_name(s.target.obj):
                    # The object is found once.
                    held = values.held(target, line)
                    yield held
                    target = Field(values.at(line, Pointee(values.at(line, Read(held.place)))),
                                   target.name)
            elif not isinstance(s.target, syntax.TpyName):
                raise NotSupported(line, f"{s.op}= on an element")
            result = values.changed(s, None if target is None else
                                    values.at(line, Read(target)))
            if target is None:
                assert isinstance(s.target, syntax.TpyName)
                target = values.place(s.target.name, line)
            yield self._store_at(target, result, line)
        elif isinstance(s, syntax.TpyReturn):
            yield from self._return(s, line)
        elif isinstance(s, syntax.TpyIf):
            syntax.only(s, "condition", "then_body", "else_body", "decided")
            yield If(self._condition(s.condition), self.body(s.then_body), self.body(s.else_body))
        elif isinstance(s, syntax.TpyWhile):
            syntax.only(s, "condition", "body", "decided")
            yield While(self._condition(s.condition), self.body(s.body))
        elif isinstance(s, syntax.TpyForEach):
            yield self._count(s, line)
        elif isinstance(s, syntax.TpyBreak):
            yield Break()
        elif isinstance(s, syntax.TpyContinue):
            yield Continue()
        elif isinstance(s, syntax.TpyBlock):
            yield from self._block(s, line)
        else:
            raise NotSupported(line, syntax.shown(s))

    def _block(self, s: sema.syntax.TpyBlock, line: int | None) -> Iterator[Stmt]:
        """The statements of a macro are the steps of one statement, at whose end their names
        end. That is the statement around the call: where the macro has a result, the compiler
        leaves it as the last of them, and its value stands after the steps. Where a macro
        without a result ends with a value of its own, that is taken for it; nobody uses it."""
        syntax = sema.syntax
        syntax.only(s, "body", "macro", "returns_nothing", "decided")
        ends = bool(s.body) and isinstance(
            s.body[-1], (syntax.TpyExprStmt, syntax.TpyReturn, syntax.TpyBlock))
        steps = self.body(s.body[:-1] if ends else s.body)
        # Behind a `return` of nothing stands no value: it stays behind the steps.
        last = self.body(s.body[-1:]) if ends else ()
        if not steps:
            yield from last
            return
        taken = [x for x in last if isinstance(x, (ExprStmt, Return)) and x.value is not None]
        end = taken[0] if taken else ExprStmt(self.values.at(line, Literal(None, Unit())))
        assert end.value is not None
        yield replace(end, value=self.values.at(line, Block(steps, end.value)))
        yield from last[len(taken):]

    def _condition(self, e: sema.syntax.TpyExpr) -> Value:
        return self._head(lambda: self.values.truth(e), Literal(False, Bool()))

    def _head(self, lowered: Callable[[], Value], instead: Literal) -> Value:
        """A value that stands before the body of a statement. The body is lowered even where
        the value is refused, so that all that is wrong is told in the same run. Nobody sees
        what stands there `instead`: a function with a problem is not used."""
        try:
            return lowered()
        except Unlowered as why:
            self.problems.append(why)
            return instead

    def _count(self, s: sema.syntax.TpyForEach, line: int | None) -> Stmt:
        """A loop over numbers. Only a variable of the function that has the type of these
        can be that of a loop in THIR: for one of the module, and for one of another type, a
        hidden one counts, and each round stores it."""
        code, values = self.values.code, self.values
        values.written(s.var, line)
        start, stop, step = sema.counted(code, s)
        gives = sema.body_type(code, sema.variable_type(code, s), line)
        t = sema.body_type(code, sema.step_type(s), line)
        sema.syntax.only(s, "var", "iterable", "body", "elem_type", "step_conversion", "iter_text",
                         "hoist_loop_var", "loop_body_rebinds", "var_live_after", "const_loop_var")
        place = values.place(s.var, line)

        def bound(e: sema.syntax.TpyExpr | None, default: int) -> Value:
            left_out = values.at(line, Literal(default, t))
            if e is None:
                return left_out
            return self._head(lambda: values.due(values.value(e), t, line), left_out)

        source = Count(bound(start, 0), bound(stop, 0), bound(step, 1))
        due = values.place_type(place, line)
        if isinstance(place, Local) and due == t:
            return ForEach(place, source, self.body(s.body))
        counts = values.hidden_local(t)
        # Of a name that a `global` statement declares the analysis says no conversion.
        number = values.into(values.at(line, Read(counts)),
                             gives if isinstance(place, Local) else due, line)
        each = values.at(line, Store(place, values.due(number, due, line)))
        return ForEach(counts, source, (each, *self.body(s.body)))

    def _store(self, name: str, value: Value, line: int | None,
               taken: Callable[[], sema.Answer]) -> Stmt:
        place = self.values.place(name, line)
        if self.decl.id.owner is not None and place == Local("self"):
            raise NotSupported(line, "an assignment to self")
        if place in self.owned:
            raise NotSupported(line, f"an assignment to the parameter {name}, which owns its "
                                     "object,")
        return self._store_at(place, value, line, taken)

    def _store_at(self, place: Place, value: Value, line: int | None,
                  taken: Callable[[], sema.Answer] | None = None) -> Stmt:
        want = self.values.place_type(place, line)
        return Store(place, self.values.due(value, want, line, taken))

    def _return(self, s: sema.syntax.TpyReturn, line: int | None) -> Iterator[Stmt]:
        sema.syntax.only(s, "value", "value_type")
        result = self.decl.result
        if s.value is None or sema.syntax.is_none(s.value):
            yield Return()
            return
        value = self.values.due(self.values.value(s.value), result, line,
                                lambda: sema.taken(self.values.code, s, "value", None))
        if isinstance(result, Unit):
            yield ExprStmt(value)
            yield Return()
        else:
            yield Return(value)

    def _import(self, s: sema.syntax.TpyImport, line: int | None) -> None:
        for module in sema.runs_modules(self.values.code.file, s):
            raise NotSupported(line, f"an import of {module}, a module with code of its own,")
