"""A whole program: the modules of the user, and what they reach of the library."""

from __future__ import annotations

from collections.abc import Callable, Collection, Iterable, Iterator
from dataclasses import dataclass, field, replace
from functools import partial

from tpy_thir import (
    ClassDecl, ClassId, FuncId, FunctionDecl, FunctionKind, Global, GlobalDecl, Index, Module,
    NativeClass, Program, ProtocolDecl, Type, Unit, Value,
)

from . import sema
from .bodies import Lowered, Names, lower_body, lower_made, lower_start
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


def lower(modules: sema.Modules, is_users: Callable[[sema.File], bool]) -> Program:
    """The program of these modules: all of those that `is_users` says are the user's, and what
    they use of the others. Raises `Refused`."""
    files = list(modules)
    return _Program(files, {sema.module_name(m): m for m in files if is_users(m)}).run()


@dataclass
class _Program:
    """Lowers a program from the modules of the user on.

      `users`: these, all of which is in the program, used or not. Of the library only what is
          used is: most of it has no THIR yet.
      `functions`: those it has reached so far.
      `classes`: the classes and protocols that these name.
      `todo`: of these, the ones whose bodies are still to be lowered.
      `defaults`: of a function and the number of a parameter, what that has where a call leaves
          it out, or why that has no THIR.
      `globals`: the variables of these classes, each with what it starts with.
      `constants`: of each module that is printed, or is asked for one, what its constants start
          with, or why that has no THIR yet.
      `problems`: what has no THIR, each with its module.
    """
    modules: list[sema.File]
    users: dict[str, sema.File]
    functions: dict[FuncId, FunctionDecl] = field(default_factory=dict)
    classes: dict[ClassId, ClassDecl | ProtocolDecl] = field(default_factory=dict)
    defaults: dict[tuple[FuncId, int], Value | Unlowered] = field(default_factory=dict)
    globals: dict[Global, GlobalDecl] = field(default_factory=dict)
    constants: dict[str, dict[Global, Value | Unlowered]] = field(default_factory=dict)
    problems: list[tuple[str, Unlowered]] = field(default_factory=list)

    def __post_init__(self) -> None:
        verdicts: sema.Verdicts = {}
        self.codes = {c.module: c for c in (
            sema.module_code(m, verdicts) for m in self.modules)}
        found = func_ids(self.modules)
        self.ids = {id(f.info): i for f, i in found}
        self.source = {i: f for f, i in found}
        self.defined = sema.by_definition(self.source.values())
        self.declared = declarations(self.modules)
        self.lines = source_lines(self.modules)
        self.known = {f.id: f for f in self.declared.functions}
        self.known_classes: dict[ClassId, ClassDecl | ProtocolDecl] = {
            c.id: c for c in (*self.declared.classes, *self.declared.protocols)}
        self.class_of = {sema.class_id(c): c for c in sema.all_classes(self.modules)}
        self.todo: list[FuncId] = []

    def run(self) -> Program:
        entry = sema.entry(self.modules)
        main = sema.module_name(entry)
        self.starts: dict[str, list[tuple[Global, Type, sema.syntax.TpyVarDecl]]] = {
            m: list(sema.constants_of(c)) for m, c in self.codes.items()}
        finals = tuple(GlobalDecl(g, t, final=True) for gs in self.starts.values()
                       for g, t, _ in gs)
        untyped: list[Global] = []
        imported: set[Global] = set()
        variables_: tuple[GlobalDecl, ...] = ()
        for m, file in self.users.items():
            brought = frozenset(sema.imported_variables(self.codes[m]))
            imported |= {Global(m, None, n) for n in brought}
            self._note(m, *_bound_twice(self.codes[m], file, brought))
            types, wrong = variables(self.codes[m], self.codes[m].variables - {
                g.name for g, _, _ in self.starts[m]})
            self._note(m, *wrong.values())
            untyped += (Global(m, None, n) for n in wrong)
            if m == main:
                # Those of other modules have no THIR yet: they would need the code there to run.
                variables_ = tuple(GlobalDecl(Global(m, None, n), t) for n, t in types.items())
        self.untyped, self.imported = frozenset(untyped), frozenset(imported)
        self.index = Index(Program((), tuple(self.known.values()), self.declared.classes,
                                   self.declared.protocols,
                                   (*variables_, *finals, *self.declared.variables), main,
                                   self.declared.builtins))
        # No declaration names the view that an output may lend a text as.
        self._take_classes(c.id for c in self.index.views.values())
        start = FuncId(main, None, MODULE_CODE, sum(
            (i.module, i.owner, i.name) == (main, None, MODULE_CODE) for i in self.source))
        for m in self.users:
            # What another module runs itself is refused where it is imported. What is not
            # supported in that is told all the same, and nothing else comes of it.
            done = lower_body(self.codes[m], FunctionDecl(
                start if m == main else FuncId(m, None, MODULE_CODE), (), Unit(), None,
                may_interrupt=True),
                self._names())
            self._note(m, *done.problems)
            if m == main:
                self.functions[start] = done.function
            self._take_whole(m)
        while self.todo:
            fid = self.todo.pop()
            code, known = self.codes[fid.module], len(self.problems)
            try:
                if fid in self.source:
                    self._lower(sema.body(self.source[fid], code), self.functions[fid])
                else:
                    self._take(code, lower_made(code, self.functions[fid], self._names(),
                                                partial(self._field_line, fid)))
            except Unlowered as e:
                self._note(fid.module, e)
            if fid in self.source and sema.is_generated(self.source[fid]):
                # Its statements stand in no file.
                assert fid.owner is not None
                for _, problem in self.problems[known:]:
                    problem.line = self.lines[ClassId(fid.module, fid.owner), None]
        while new := [m for m in self._printed() if m not in self.constants]:
            for m in new:
                self._take_constants(m)
        if self.problems:
            raise Refused(self.problems)
        functions = (self.functions[start],
                     *(self.functions[i] for i in self.known if i in self.functions))
        classes = [self.classes[i] for i in self.known_classes if i in self.classes]
        constants = [replace(g, value=v) for g in finals
                     for v in [self.constants.get(g.place.module, {}).get(g.place)]
                     if isinstance(v, Value)]
        return Program(tuple(Module(m, start if m == main else None) for m in dict.fromkeys((
                           *(d.id.module for d in (*functions, *classes,
                                                   *self.declared.builtins)),
                           *(g.place.module for g in constants)))),
                       functions, tuple(c for c in classes if isinstance(c, ClassDecl)),
                       tuple(c for c in classes if isinstance(c, ProtocolDecl)),
                       (*variables_, *constants, *(self.globals[g.place]
                                                   for g in self.declared.variables
                                                   if g.place in self.globals)), main,
                       self.declared.builtins)

    def _take_whole(self, module: str) -> None:
        """Takes all that a module of the user defines. What it runs is no part of that."""
        file, code, functions = self.users[module], self.codes[module], []
        self._note(module, *sema.refuse_declarations(code))
        self._take_constants(module)
        for d, f in sema.functions_of(file, self.defined):
            if f is None:
                self._note(module, NotSupported(sema.syntax.line_of(d), "this form of a function"))
            else:
                functions.append(f)
        for f in (*functions, *sema.methods_of(code)):
            try:
                self._reach(self.ids[id(f.info)], sema.line(f), "")
            except Unlowered as e:
                self._note(module, e)
        for c in sema.usable_classes(code):
            self._take_classes([sema.class_id(c)])
            made = _init_of(sema.class_id(c))
            # Not one that no call can be meant for: an object in it needs arguments. One that
            # stands in the program is reached above.
            if made in self.known and made not in self.source:
                self._reach(made, None, "")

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
            raise _again(why, line, used)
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
        self.functions[decl.id] = decl
        self._take_classes(uses(decl))
        if decl.native is None:
            self.todo.append(decl.id)
            defaults = [self._default(decl.id, k) for k in range(len(decl.params))]
            self.functions[decl.id] = replace(decl, params=tuple(
                replace(p, default=v if isinstance(v, Value) else None)
                for p, v in zip(decl.params, defaults)))

    def _default(self, fid: FuncId, k: int) -> Value | Unlowered:
        if (fid, k) not in self.defaults:
            self.defaults[fid, k] = self._lowered_default(fid, k)
        return self.defaults[fid, k]

    def _lowered_default(self, fid: FuncId, k: int) -> Value | Unlowered:
        source, decl = self.source.get(fid), self.known[fid]
        k_written = k - int(decl.kind is not FunctionKind.FUNCTION)
        e = sema.default_of(source.info, k_written) if source is not None and k_written >= 0 \
            else None
        if e is None:
            return MissingFact(None, f"default of {decl.params[k].name}", "registration")
        named: tuple[object, object] | None = (e, None)  # until it is known that it names none
        try:
            named = sema.judged(e)
            return lower_start(self.codes[fid.module], e, decl.params[k].type, self._names(),
                               sema.syntax.line_of(e))
        except Unlowered as why:
            if named is not None and named[0] is not None:
                # It is there as soon as what it names is, so no output goes without it.
                self._note(fid.module, why)
            return why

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
            if isinstance(found, ClassDecl) and not isinstance(found.fields, NativeClass):
                starts = self._start_values(found)
                self.classes[id] = replace(found, fields=tuple(
                    replace(f, default=starts.get(f.name)) for f in found.fields))
                for g in self.index.class_vars[id]:
                    self.globals[g.place] = replace(g, value=starts.get(g.place.name))
                self._take_end(id)
            if isinstance(found, ProtocolDecl):
                for f in self.index.members.get(id, ()):
                    self.functions[f.id] = f
                    todo += uses(f)

    def _take_end(self, c: ClassId) -> None:
        """Takes the `__del__` of a class of a library: no call names it, and it runs wherever an
        object of the class ends. Without THIR for it there is no program, as its objects would
        end without a word. What a module of the user defines is taken anyway."""
        end = FuncId(c.module, c.name, "__del__")
        if end in self.source and c.module not in self.users:
            try:
                self._reach(end, sema.line(self.source[end]), "")
            except Unlowered as e:
                self._note(c.module, e)

    def _start_values(self, c: ClassDecl) -> dict[str, Value]:
        """What the fields and variables of a class start with, as far as that has THIR."""
        cls, found = self.class_of[c.id], {}
        code, names = replace(self.codes[c.id.module], owner=cls.info), self._names()
        types = {**{f.name: f.type for f in c.known_fields},
                 **{g.place.name: g.type for g in self.index.class_vars[c.id]}}
        for name, e, line in sema.start_values(cls):
            try:
                if e is None:
                    raise NotSupported(line, "a default of a field that is no constant")
                found[name] = lower_start(code, e, types[name], names, line)
            except Unlowered as why:
                self._note(c.id.module, why)
        return found

    def _printed(self) -> dict[str, None]:
        """The modules that an output makes something of beside constants: functions with a body
        and classes it does not provide."""
        return dict.fromkeys((
            *(f.id.module for f in self.functions.values() if f.native is None),
            *(c.id.module for c in self.classes.values() if isinstance(c, ClassDecl)
              and not isinstance(c.fields, NativeClass))))

    def _take_constants(self, module: str) -> None:
        """Takes all constants of a module, in their order: each reads only those above it. One
        that nobody reads may fail before any code runs, too."""
        if module in self.constants:
            return
        found = self.constants[module] = {}
        code, names = self.codes[module], self._names()
        for g, t, s in self.starts[module]:
            line = sema.syntax.line_of(s)
            try:
                assert s.init is not None
                found[g] = lower_start(code, s.init, t, names, line)
            except Unlowered as e:
                found[g] = e
                if module in self.users:
                    self._note(module, e)

    def _lower(self, code: sema.Code, decl: FunctionDecl) -> None:
        self._take(code, lower_body(code, decl, self._names()))

    def _field_line(self, init: FuncId, field: str) -> int | None:
        assert init.owner is not None
        return self.lines.get((ClassId(init.module, init.owner), field))

    def _take(self, code: sema.Code, done: Lowered) -> None:
        self.functions[done.function.id] = done.function
        self._note(code.module, *done.problems)

    def _names(self) -> Names:
        def use(info: sema.FunctionInfo, line: int | None) -> FuncId:
            fid = self.ids.get(id(info))
            if fid is None:
                raise NotSupported(line, f"a call of {info.name}")
            self._reach(fid, line, f"the function {fid.name}")
            return fid

        def constructor(c: ClassId, line: int | None) -> FuncId:
            fid = _init_of(c)
            self._reach(fid, line, f"the function {fid.name}")
            return fid

        def default(fid: FuncId, k: int, line: int | None) -> Value:
            found = self._default(fid, k)
            if isinstance(found, Unlowered):
                raise _again(found, line)
            return replace(found)  # a node of its own for each call

        def variable(g: Global, line: int | None) -> None:
            if g.owner is not None:
                self._take_classes([ClassId(g.module, g.owner)])
                return
            self._take_constants(g.module)
            why = self.constants[g.module].get(g)
            if g.module not in self.users and isinstance(why, Unlowered):
                raise _again(why, line, g.name)

        return Names(self.index, use, constructor, default, variable, self.untyped,
                     self.imported)


def _again(why: Unlowered, line: int | None, used: str = "") -> Unlowered:
    """Why something has no THIR, told where it is used: as what, where `used` says that."""
    if isinstance(why, MissingFact):
        return MissingFact(line, why.fact, why.provider)
    assert isinstance(why, NotSupported)
    return NotSupported(line, f"{used} ({why.what})" if used else why.what)


def _init_of(c: ClassId) -> FuncId:
    """The constructor of a class that a body can have objects of: it has one at most."""
    return FuncId(c.module, c.name, "__init__")


def _bound_twice(code: sema.Code, file: sema.File,
                 imported: Collection[str]) -> Iterator[NotSupported]:
    """The names of a module that are a function or an import and a variable, too. That of an
    `imported` variable is told at each write."""
    others = {name: ("an imported name", line) for name, line in sema.imported_names(file)
              if name not in imported}
    for d, _ in sema.functions_of(file, {}):
        others[d.name] = "a function", sema.syntax.line_of(d) or 0
    for c, at in sema.classes_of(file):
        others[sema.class_id(c).name] = "a class", at or 0
    for s, line in declared(code.statements):
        name = sema.syntax.bound_name(s)
        if name in others:
            what, first = others.pop(name)
            # Where the second of the two stands.
            yield NotSupported(max(first, line or 0), f"{name}, {what} and a variable,")
