"""A whole program: the user's module, and what it reaches of the others."""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from functools import partial

from tpy_thir import (
    ClassDecl, ClassId, FuncId, FunctionDecl, FunctionKind, Global, GlobalDecl, Index, Module,
    NativeClass, Program, ProtocolDecl, Unit, walk,
)

from . import sema
from .bodies import Lowered, Names, lower_body, lower_made
from .bodies.statements import declared, variables
from .declarations import declarations, func_ids, source_lines, uses
from .errors import MissingFact, NotSupported, Unlowered, UsesNotSupported

# What the code of a module is called. A function of the source with this name has
# another number.
MODULE_CODE = "__init__"


class Refused(Exception):
    """What of a program has no THIR: all such places, each with its module, in the
    order of the source."""

    def __init__(self, problems: Iterable[tuple[str, Unlowered]]) -> None:
        # Two places of one line may say the same.
        once = {(m, e.line, str(e)): (m, e) for m, e in problems}
        self.problems = tuple(sorted(once.values(), key=lambda p: (p[0], p[1].line or 0)))
        super().__init__("; ".join(f"{m}:{e.line}: {e}" for m, e in self.problems))


def lower(modules: sema.Modules) -> Program:
    """The program of these modules, every body that runs in it lowered; raises
    `Refused`."""
    return _Program(list(modules)).run()


@dataclass
class _Program:
    """Lowers a program from the code of its entry module on.

      `functions`: those it has reached so far.
      `classes`: the classes and protocols that these name.
      `todo`: of these, the ones whose bodies are still to be lowered.
      `problems`: what has no THIR, each with its module.
    """
    modules: list[sema.File]
    functions: dict[FuncId, FunctionDecl] = field(default_factory=dict)
    classes: dict[ClassId, ClassDecl | ProtocolDecl] = field(default_factory=dict)
    problems: list[tuple[str, Unlowered]] = field(default_factory=list)

    def __post_init__(self) -> None:
        verdicts: sema.Verdicts = {}
        self.codes = {c.module: c for c in (
            sema.module_code(m, verdicts) for m in self.modules)}
        found = func_ids(self.modules)
        self.ids = {id(f.info): i for f, i in found}
        self.source = {i: f for f, i in found}
        self.declared = declarations(self.modules)
        self.lines = source_lines(self.modules)
        self.known = {f.id: f for f in self.declared.functions}
        self.known_classes: dict[ClassId, ClassDecl | ProtocolDecl] = {
            c.id: c for c in (*self.declared.classes, *self.declared.protocols)}
        self.todo: list[FuncId] = []

    def run(self) -> Program:
        entry = sema.entry(self.modules)
        main = sema.module_name(entry)
        code = self.codes[main]
        self._note(main, *sema.refuse_declarations(code))
        self._note(main, *_bound_twice(code, entry))
        types, wrong = variables(code, code.variables)
        self._note(main, *wrong.values())
        self.untyped = frozenset(Global(main, None, n) for n in wrong)
        variables_ = tuple(GlobalDecl(Global(main, None, n), t) for n, t in types.items())
        self.index = Index(Program((), tuple(self.known.values()), self.declared.classes,
                                   self.declared.protocols,
                                   (*variables_, *self.declared.variables), main,
                                   self.declared.builtins))
        # No declaration names the view that an output may lend a text as.
        self._take_classes(c.id for c in self.index.views.values())
        named = sum((i.module, i.owner, i.name) == (main, None, MODULE_CODE) for i in self.source)
        start = FunctionDecl(FuncId(main, None, MODULE_CODE, named), (), Unit(), None)
        self._lower(code, start)
        for d, f in sema.functions_of(entry, self.source.values()):
            line = sema.syntax.line_of(d)
            try:
                if f is None:
                    raise NotSupported(line, "this form of a function")
                self._reach(self.ids[id(f.info)], sema.line(f), "")
            except Unlowered as e:
                self._note(main, e)
        for f in sema.methods_of(self.codes[main]):
            try:
                self._reach(self.ids[id(f.info)], sema.line(f), "")
            except Unlowered as e:
                self._note(main, e)
        for c in sema.usable_classes(self.codes[main]):
            made = _init_of(sema.class_id(c))
            # Not one that no call can be meant for: an object in it needs arguments. One that
            # stands in the program is reached above.
            if made in self.known and made not in self.source:
                self._reach(made, None, "")
        while self.todo:
            fid = self.todo.pop()
            code, known = self.codes[fid.module], len(self.problems)
            try:
                if fid in self.source:
                    self._lower(sema.body(self.source[fid], code), self.known[fid])
                else:
                    self._take(code, lower_made(code, self.known[fid], self._names(),
                                                partial(self._field_line, fid)))
            except Unlowered as e:
                self._note(fid.module, e)
            if fid in self.source and sema.is_generated(self.source[fid]):
                # Its statements stand in no file.
                assert fid.owner is not None
                for _, problem in self.problems[known:]:
                    problem.line = self.lines[ClassId(fid.module, fid.owner), None]
        if self.problems:
            raise Refused(self.problems)
        functions = (self.functions[start.id],
                     *(self.functions[i] for i in self.known if i in self.functions))
        classes = [c for c in self.known_classes.values() if c.id in self.classes]
        return Program(tuple(Module(m, start.id if m == main else None) for m in dict.fromkeys(
                           d.id.module for d in (*functions, *classes, *self.declared.builtins))),
                       functions, tuple(c for c in classes if isinstance(c, ClassDecl)),
                       tuple(c for c in classes if isinstance(c, ProtocolDecl)),
                       (*variables_, *(g for g in self.declared.variables
                                       if g.place.owner is not None and ClassId(
                                           g.place.module, g.place.owner) in self.classes)), main,
                       self.declared.builtins)

    def _note(self, module: str, *problems: Unlowered) -> None:
        self.problems += [(module, e) for e in problems]

    def _reach(self, fid: FuncId, line: int | None, used: str) -> None:
        """Takes a function into the program. `line` is where that is asked for;
        `used` says what is asked for there, nothing where the function itself stands."""
        if fid in self.functions:
            return
        source, code = self.source.get(fid), self.codes[fid.module]
        decl = self.known.get(fid)
        if source is None:
            # Of the class it is known already that a body can have objects of it.
            if decl is None:
                raise MissingFact(line, f"constructor of {fid.owner}", "the analysis")
            self._enter(decl)
            return
        if decl is None:
            why = self.declared.left_out[fid]
            if isinstance(why, (MissingFact, UsesNotSupported)):
                # A type that no body can use yet is told as everywhere else, and no answer about
                # it has to be there.
                if source.owner is not None:
                    sema.refuse_owner(code, source, line)
                sema.refuse_signature(code, source, line)
            if isinstance(why, MissingFact):
                raise MissingFact(line, why.fact, why.provider)
            assert isinstance(why, NotSupported)
            raise NotSupported(line, f"{used} ({why.what})" if used else why.what)
        if fid.owner is not None:
            owner = ClassId(fid.module, fid.owner)
            of = self.known_classes.get(owner)
            if isinstance(of, ClassDecl) and not isinstance(of.fields, NativeClass):
                sema.refuse_owner(code, source, line)
            elif decl.kind is not FunctionKind.METHOD or owner not in self.index.builtins:
                raise NotSupported(line, f"a call of {fid.owner}.{fid.name}")
        sema.refuse_signature(code, source, line)
        self._enter(decl)

    def _enter(self, decl: FunctionDecl) -> None:
        if decl.native is None:
            self.todo.append(decl.id)
        self.functions[decl.id] = decl
        self._take_classes(uses(decl))

    def _take_classes(self, ids: Iterable[ClassId]) -> None:
        """Takes these classes and protocols, and all that they name. What a protocol asks for
        belongs to it."""
        todo = list(ids)
        while todo:
            id = todo.pop()
            if id in self.classes:
                continue
            found = self.classes[id] = self.known_classes[id]
            todo += uses(found)
            if isinstance(found, ProtocolDecl):
                for f in self.index.members.get(id, ()):
                    self.functions[f.id] = f
                    todo += uses(f)

    def _lower(self, code: sema.Code, decl: FunctionDecl) -> None:
        self._take(code, lower_body(code, decl, self._names()))

    def _field_line(self, init: FuncId, field: str) -> int | None:
        assert init.owner is not None
        return self.lines.get((ClassId(init.module, init.owner), field))

    def _take(self, code: sema.Code, done: Lowered) -> None:
        self.functions[done.function.id] = done.function
        # Its variables need nothing else of a class.
        self._take_classes({ClassId(g.module, g.owner): None for g in walk(done.function.statements)
                            if isinstance(g, Global) and g.owner is not None})
        self._note(code.module, *done.problems)

    def _names(self) -> Names:
        def use(info: sema.FunctionInfo, line: int | None) -> FuncId:
            fid = self.ids.get(id(info))
            if fid is None:
                raise NotSupported(line, f"a call of {info.name}")
            self._reach(fid, line, f"the function {fid.name}")
            return fid

        def constructor(c: ClassId, line: int | None
                        ) -> tuple[FuncId, tuple[sema.syntax.TpyExpr, ...]]:
            fid = _init_of(c)
            self._reach(fid, line, f"the function {fid.name}")
            source = self.source.get(fid)
            return fid, sema.defaults(source.info, line) if source is not None else ()

        return Names(self.index, use, constructor, self.untyped)


def _init_of(c: ClassId) -> FuncId:
    """The constructor of a class that a body can have objects of: it has one at most."""
    return FuncId(c.module, c.name, "__init__")


def _bound_twice(code: sema.Code, file: sema.File) -> Iterator[NotSupported]:
    """The names of a module that are a function or an import and a variable, too."""
    others = {name: ("an imported name", line) for name, line in sema.imported_names(file)}
    for d, _ in sema.functions_of(file, ()):
        others[d.name] = "a function", sema.syntax.line_of(d) or 0
    for c, at in sema.classes_of(file):
        others[sema.class_id(c).name] = "a class", at or 0
    for s, line in declared(code.statements):
        name = sema.syntax.bound_name(s)
        if name in others:
            what, first = others.pop(name)
            # Where the second of the two stands.
            yield NotSupported(max(first, line or 0), f"{name}, {what} and a variable,")
