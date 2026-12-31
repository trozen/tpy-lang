"""The names each top-level statement of a module binds when CPython runs
it (`TpyModule.run_statements`), in source order.
"""
from __future__ import annotations

import bisect
from collections.abc import Iterable
from dataclasses import dataclass
from enum import Enum

from .identity_map import IdentityMap
from .outer_names import OwnKind
from .parse.nodes import (
    ImportRecord, RunStatement, SourceLocation, TpyBreak, TpyContinue, TpyDelVar,
    TpyBinOp, TpyEnum, TpyExpr, TpyForEach, TpyFunction, TpyIf, TpyIfExpr, TpyModule, TpyNestedDef,
    TpyProtocol, TpyRecord, TpyWhile, statement_binds,
    TpyNamedExpr, TpyStmt, TpyVarDecl, sure_walrus_targets,
    unanalyzed_truth, walk_expr_tree, walrus_bindings, written_names,
)


class RunBindingKind(Enum):
    """How a top-level statement binds a name."""
    # `import m` / `from m import x`: `RunBinding.target` says what.
    IMPORT = "import"
    # `from m import *`: binds what `m` exports, which only the importer's
    # TPy surface knows (`RunBinding.name` is "*").
    STAR = "star import"
    # `def` / `class` / protocol / enum.
    DEFINITION = "definition"
    # `type X = ...`.
    TYPE_ALIAS = "type alias"
    # Any other statement binding the name (an assignment, a loop target,
    # a `with` / `except` capture, a def inside a block, ...).
    ASSIGNMENT = "assignment"
    # A bare annotation (`x: T`), which binds nothing in CPython.
    DECLARATION = "declaration"
    # A module-level `del` of the name.
    DELETION = "deletion"


@dataclass(frozen=True)
class ImportTarget:
    """What an import binds a name to: module `module` itself (`name`
    None: `import m`, `import a.b as m`) or its attribute `name` (`from
    module import name`, which may be a submodule)."""
    module: str
    name: str | None = None


@dataclass(frozen=True)
class RunBinding:
    """One binding of `name` by run statement `index` (`stmt`). `certain`
    when the statement binds it whenever it runs (a simple statement);
    a compound statement (`if`, `for`, `try`, ...) may not, nor a walrus
    in an operand that may be skipped (`False and (x := 1)`). `node` is the
    statement node binding it, inside a run statement holding several.
    `def_loc` is the first `def` of the name inside a compound statement:
    a definition site."""
    name: str
    index: int
    stmt: RunStatement
    kind: RunBindingKind
    certain: bool = True
    target: ImportTarget | None = None
    node: TpyStmt | None = None
    def_loc: SourceLocation | None = None

    @property
    def line(self) -> int:
        loc = getattr(self.node, "loc", None)
        return loc.line if loc is not None else self.stmt.line

    @property
    def position(self) -> tuple[int, int]:
        """Where the binding defines its name, as (line, column): a block's
        `def` by its own."""
        loc = self.def_loc or getattr(self.node, "loc", None)
        if loc is not None:
            return loc.line, loc.column
        return self.stmt.line, self.stmt.loc.column

    @property
    def def_line(self) -> int:
        return self.position[0]


def statement_at(statements: list[RunStatement],
                 starts: list[tuple[int, int]],
                 loc: SourceLocation) -> int | None:
    """The index of the run statement of `statements` (starting at
    `starts`) whose span holds `loc`."""
    k = bisect.bisect_right(starts, (loc.line, loc.column)) - 1
    if k >= 0 and statements[k].contains(loc):
        return k
    return None


def import_bindings(index: int, stmt: RunStatement,
                    record: ImportRecord) -> list[RunBinding]:
    """The names import statement `record` binds, in its order."""
    if not record.from_module:
        # `import a.b` binds `a` to module `a`; `import a.b as m` binds
        # `m` to `a.b`, and `from .. import m` at the root is `import m`.
        return [RunBinding(alias or dotted.split(".")[0], index, stmt,
                           RunBindingKind.IMPORT,
                           target=ImportTarget(
                               dotted if alias else dotted.split(".")[0]))
                for dotted, alias in record.modules or record.names]
    if record.star:
        return [RunBinding("*", index, stmt, RunBindingKind.STAR,
                           target=ImportTarget(record.from_module))]
    return [RunBinding(local, index, stmt, RunBindingKind.IMPORT,
                       target=ImportTarget(record.from_module, original))
            for original, local in record.names]


def _walrus_targets(exprs: list[TpyExpr]) -> set[str]:
    out: set[str] = set()

    def visit(e: TpyExpr) -> bool:
        if isinstance(e, TpyNamedExpr):
            out.add(e.target)
        return True
    for e in exprs:
        walk_expr_tree(e, visit)
    return out


def walrus_outcome(stmt: TpyStmt) -> tuple[set[str], set[str]]:
    """The walrus targets of simple statement `stmt` that may stay unbound
    when it completes (one in an operand that may be skipped), and those
    that stay unbound whenever it completes, but a name the statement also
    binds otherwise (`x = ... and (x := 1)`) in neither."""
    surely = stmt.surely_evaluated_exprs()
    otherwise = written_names(stmt, walrus=False)
    reached = _walrus_targets(surely) - otherwise
    # A simple statement evaluates an expression outside its surely
    # evaluated ones only on its way to raising (an `assert` message).
    raising = _walrus_targets([e for e in stmt.exprs()
                               if not any(e is x for x in surely)])
    return (reached - sure_walrus_targets(surely),
            raising - reached - otherwise)


class _StatementWalk:
    """One walk of a top-level statement: the names it binds, in order,
    and those it may leave bound (`statement_binds`' `held_after` rule),
    the first `def` of each, and its `del`s, in walk order: source order
    but for a `try`, whose `else` and `finally` come before its handlers
    (`TpyTry.sub_bodies`)."""

    def __init__(self, stmt: TpyStmt) -> None:
        self.bound: list[str] = []
        self.declared: set[str] = set()
        self.defs: dict[str, SourceLocation] = {}
        self.dels: list[TpyDelVar] = []
        self.jumps = 0
        self.held = self._flow([stmt], frozenset())

    def _flow(self, stmts: list[TpyStmt], held: frozenset[str]) -> frozenset[str]:
        """The names `stmts` may leave bound, `held` bound before them: a
        `del` unbinds, an `if` holds what either arm may, a loop what
        running its body none or some times may. A statement whose flow may
        skip a `del` -- a `try`, `with` or `match`, a loop with a `break` /
        `continue` -- holds every name it binds."""
        for st in stmts:
            start, jumps = len(self.bound), self.jumps
            statement_binds(st, lambda name, _loc: self.bound.append(name),
                            self.declared, held_after=True)
            if isinstance(st, TpyNestedDef):
                loc = st.func.loc
                prior = self.defs.get(st.func.name)
                # A `try` lists its `else` before its handlers.
                if loc is not None and (prior is None or (
                        loc.line, loc.column) < (prior.line, prior.column)):
                    self.defs[st.func.name] = loc
            elif isinstance(st, TpyDelVar):
                self.dels.append(st)
                held = held - set(st.names)
                continue
            elif isinstance(st, (TpyBreak, TpyContinue)):
                self.jumps += 1
            if isinstance(st, TpyIf):
                walrus = {ne.target for ne in walrus_bindings(st)}
                held = (self._flow(st.then_body, held | walrus)
                        | self._flow(st.else_body, held | walrus))
                continue
            if isinstance(st, (TpyWhile, TpyForEach)):
                walrus = {ne.target for ne in walrus_bindings(st)}
                head = {st.var} if isinstance(st, TpyForEach) else set()
                ran = held | walrus | self._flow(st.body, held | walrus | head)
                after = self._flow(st.orelse, ran)
                if self.jumps == jumps:
                    held = after
                    continue
            else:
                for sub in st.sub_bodies():
                    self._flow(sub, held)
            held = held | set(self.bound[start:])
        return held


def _statement_row(index: int, stmt: RunStatement
                   ) -> tuple[list[RunBinding], list[RunBinding]]:
    """The names run statement `stmt` (the module's `index`-th) binds, in
    its order, and the module-level `del`s it holds, in theirs. A function
    body's `del` of a `global` name is sema's to judge."""
    node = stmt.node
    if isinstance(node, ImportRecord):
        return import_bindings(index, stmt, node), []
    if isinstance(node, str):
        return [RunBinding(node, index, stmt, RunBindingKind.TYPE_ALIAS)], []
    if not isinstance(node, list):
        if node is None or not hasattr(node, "name"):
            return [], []
        return [RunBinding(node.name, index, stmt, RunBindingKind.DEFINITION)], []
    out: list[RunBinding] = []
    dels: list[TpyDelVar] = []
    for s in node:
        if isinstance(s, TpyVarDecl):
            # The initializer's walrus targets bind before the name.
            unsure, unbound = walrus_outcome(s)
            out.extend(RunBinding(ne.target, index, stmt,
                                  RunBindingKind.ASSIGNMENT,
                                  ne.target not in unsure, node=s)
                       for ne in walrus_bindings(s)
                       if ne.target not in unbound)
            out.append(RunBinding(
                s.name, index, stmt,
                RunBindingKind.ASSIGNMENT if s.binds_value
                else RunBindingKind.DECLARATION, node=s))
            continue
        compound = bool(s.sub_bodies())
        unsure, unbound = (set(), set()) if compound else walrus_outcome(s)
        walk = _StatementWalk(s)
        dels.extend(walk.dels)
        # A name the statement binds and then deletes is not held.
        out.extend(RunBinding(name, index, stmt, RunBindingKind.ASSIGNMENT,
                              not compound and name not in unsure, node=s,
                              def_loc=walk.defs.get(name))
                   for name in dict.fromkeys(walk.bound)
                   if name not in walk.declared and name not in unbound
                   and (name in walk.held or name in walk.defs))
    return out, [RunBinding(name, index, stmt, RunBindingKind.DELETION, d in node, node=d)
                 for d in dels for name in d.names]


def statement_events(index: int, stmt: RunStatement) -> list[RunBinding]:
    """What run statement `stmt` does to the module's names as written: the
    bindings, then the `del`s."""
    bound, dels = _statement_row(index, stmt)
    return [*bound, *dels]


def declaration_kind(stmt: RunStatement) -> str | None:
    """How a message names what run statement `stmt` declares: a def, class,
    protocol, enum (`RunBindingKind.DEFINITION`) or type alias, else None."""
    node = stmt.node
    return ("type alias" if isinstance(node, str)
            else "function" if isinstance(node, TpyFunction)
            else "class" if isinstance(node, TpyRecord)
            else "protocol" if isinstance(node, TpyProtocol)
            else "enum" if isinstance(node, TpyEnum) else None)


def import_spelling(stmt: RunStatement) -> str:
    """Import statement `stmt`, quoted as written."""
    record = stmt.node
    assert isinstance(record, ImportRecord)
    if record.from_module is None:
        return "'import " + ", ".join(
            d + (f" as {a}" if a else "") for d, a in record.modules) + "'"
    source = record.written_from or record.from_module
    if record.star:
        return f"'from {source} import *'"
    return f"'from {source} import " + ", ".join(
        o + (f" as {l}" if l != o else "") for o, l in record.names) + "'"


def pair_overload_stubs(defs: list[TpyFunction]
                        ) -> tuple[list[tuple[TpyFunction, list[TpyFunction]]],
                                   dict[str, list[TpyFunction]]]:
    """Every non-stub def of `defs` in source order with the overload stubs
    it implements -- a name's pending stubs go to the FIRST following
    non-stub; [] for none -- and the stubs no def follows (`@dispatch`
    sets)."""
    pending: dict[str, list[TpyFunction]] = {}
    paired: list[tuple[TpyFunction, list[TpyFunction]]] = []
    for func in defs:
        if func.is_overload_stub:
            pending.setdefault(func.name, []).append(func)
        else:
            paired.append((func, pending.pop(func.name, None) or []))
    return paired, pending


def defined_by(first: RunBinding) -> str:
    """How a redefinition refusal names definition `first`."""
    if first.kind is RunBindingKind.IMPORT:
        return import_spelling(first.stmt)
    kind = ("function" if first.def_loc is not None
            else declaration_kind(first.stmt) or "binding")
    return ("an " if kind[0] in "aeiou" else "a ") + kind


def deletion_message(name: str, first: RunBinding) -> str:
    """The refusal of a module-level `del` of `name`, which `first` defines."""
    return (f"'{name}' is defined by {defined_by(first)} on line "
            f"{first.def_line}; a module-level definition cannot be deleted "
            f"in TPy")


def redefinition_message(name: str, by: str, line: int | None,
                         what: str = "") -> str:
    """The refusal of a second definition of `name`, which `by` on line
    `line` defines first."""
    at = f" on line {line}" if line is not None else ""
    return (f"'{name}'{what} is already defined by {by}{at}; "
            f"a module-level name has one definition in TPy")


def _live_walruses(exprs: Iterable[TpyExpr | None]) -> set[str]:
    """The names a `:=` under `exprs` binds, but for operands that never run."""
    out: set[str] = set()
    stack = list(exprs)
    while stack:
        e = stack.pop()
        if e is None:
            continue
        if isinstance(e, TpyNamedExpr):
            out.add(e.target)
        if isinstance(e, TpyBinOp) and e.op in ("&&", "||") \
                and unanalyzed_truth(e.left) is (e.op == "||"):
            stack.append(e.left)
        elif isinstance(e, TpyIfExpr) and (truth := unanalyzed_truth(e.condition)) is not None:
            stack += [e.condition, e.then_expr if truth else e.else_expr]
        else:
            stack += e.children()
    return out


def _assigned_names(statements: list[RunStatement]) -> frozenset[str]:
    """The names the module assigns or deletes: in its statements, or in a def
    that declares them `global`. An arm that never runs assigns nothing."""
    out: set[str] = set()

    def walk(stmts: list[TpyStmt], among: set[str] | None) -> None:
        for s in stmts:
            if not isinstance(s, TpyVarDecl) or s.binds_value:
                names = written_names(s, walrus=False) | _live_walruses(s.exprs())
                out.update(names if among is None else names & among)
            if isinstance(s, TpyNestedDef):
                enter(s.func)
            elif isinstance(s, TpyIf):
                truth = unanalyzed_truth(s.condition)
                walk(s.then_body if truth is not False else [], among)
                walk(s.else_body if truth is not True else [], among)
            elif isinstance(s, TpyWhile) and unanalyzed_truth(s.condition) is False:
                walk(s.orelse, among)
            else:
                for body in s.sub_bodies():
                    walk(body, among)

    def enter(func: TpyFunction) -> None:
        walk(func.body or [], set(func.names_global))

    for stmt in statements:
        if isinstance(stmt.node, list):
            walk(stmt.node, None)
        else:
            for func in stmt.functions():
                enter(func)
    return frozenset(out)


_DEFINING = (RunBindingKind.DEFINITION, RunBindingKind.TYPE_ALIAS,
             RunBindingKind.IMPORT)


class ModuleBindings:
    """Every binding a module's top-level statements make, in source order
    and by name (a star import's under "*"), and their module-level
    `del`s."""

    def __init__(self, statements: list[RunStatement]) -> None:
        self.statements = statements
        self._starts = [(s.loc.line, s.loc.column) for s in statements]
        rows = [_statement_row(k, stmt) for k, stmt in enumerate(statements)]
        self._rows: IdentityMap[RunStatement, list[RunBinding]] = IdentityMap(
            (stmt, bound) for stmt, (bound, _dels) in zip(statements, rows))
        # A bare annotation binds nothing.
        self._in_order = [b for bound, _dels in rows for b in bound
                          if b.kind is not RunBindingKind.DECLARATION]
        self._declared = {b.name for bound, _dels in rows for b in bound
                          if b.kind is RunBindingKind.DECLARATION}
        self.deletions: list[RunBinding] = [d for _bound, dels in rows for d in dels]
        self._by_name: dict[str, list[RunBinding]] = {}
        for b in self._in_order:
            self._by_name.setdefault(b.name, []).append(b)
        self._assigned: frozenset[str] | None = None

    def statement_bindings(self, stmt: RunStatement) -> list[RunBinding]:
        """The names run statement `stmt` of the module binds, in its
        order, a bare annotation's included."""
        return self._rows[stmt]

    def statement_events(self, stmt: RunStatement) -> list[RunBinding]:
        """`statement_events` of run statement `stmt` of the module."""
        return [*self._rows[stmt], *(d for d in self.deletions if d.stmt is stmt)]

    def binding_of(self, stmt: RunStatement, name: str) -> RunBinding | None:
        """The binding of `name` run statement `stmt` makes, if it makes
        one."""
        return next((b for b in self._rows[stmt] if b.name == name), None)

    def statement_at(self, loc: SourceLocation) -> int | None:
        return statement_at(self.statements, self._starts, loc)

    def runs_at_import(self, index: int) -> bool:
        """Whether run statement `index` runs its body when the module is
        imported -- a `def`'s body runs only when it is called."""
        return not isinstance(self.statements[index].node, TpyFunction)

    def definition_sites(self, name: str) -> list[RunBinding]:
        """Every definition of `name`: a def, class, type alias, explicit
        import, and a def in a block."""
        return [b for b in self._by_name.get(name, []) if _defines(b)]

    def redefinitions(self) -> list[tuple[RunBinding, RunBinding]]:
        """Each definition of a name after its first that is not of the
        first's overload set, nor a block's def after another block's, with
        that first, by where the later one defines the name."""
        paired, pending = pair_overload_stubs(
            [s.node for s in self.statements if isinstance(s.node, TpyFunction)])
        owner: IdentityMap[object, TpyFunction] = IdentityMap(
            (f, stubs[0]) for stubs in pending.values() for f in stubs)
        owner.update((f, impl) for impl, stubs in paired for f in [impl, *stubs])
        key = lambda b: owner.get(b.stmt.node, b)  # noqa: E731
        defined = {b.name for b in self._in_order if b.kind in _DEFINING}
        firsts: dict[str, RunBinding] = {}
        top: set[str] = set()
        out: list[tuple[RunBinding, RunBinding]] = []
        for b in self._in_order:
            if not _defines(b) or b.name not in defined:
                continue
            first = firsts.setdefault(b.name, b)
            if first is not b and key(b) is not key(first) and (
                    b.kind in _DEFINING or b.name in top):
                out.append((first, b))
            if b.kind in _DEFINING:
                top.add(b.name)
        out.sort(key=lambda pair: pair[1].position)
        return out

    def defines(self, name: str) -> bool:
        """Whether the module's own `def`, class or type alias binds `name`: every
        read in the module means it, one above the statement too."""
        held = self.held_binding(name)
        return held is not None and held.kind in _DEFINING

    def assigns(self, name: str) -> bool:
        """Whether the module assigns or deletes `name` anywhere, by any form:
        the name is then its variable in the whole file."""
        if self._assigned is None:
            self._assigned = _assigned_names(self.statements)
        return name in self._assigned

    def reassigns(self, name: str, star: ImportRecord | None) -> bool:
        """Whether an assignment that runs whenever the module does binds
        `name` below its last import (`star`, where that brings it)."""
        last = next((b for b in reversed(self.of(name)) if b.certain
                     and (b.name == name or b.stmt.node is star)), None)
        return last is not None and last.kind is RunBindingKind.ASSIGNMENT

    def deleted_definitions(self) -> list[tuple[RunBinding, RunBinding]]:
        """Each `del` of a name the module defines, with that definition: a
        def, class or type alias wherever it stands, an import only before
        the `del` -- one after it deletes a variable."""
        out: list[tuple[RunBinding, RunBinding]] = []
        for d in self.deletions:
            sites = [b for b in self.definition_sites(d.name)
                     if b.kind is not RunBindingKind.IMPORT
                     or b.position < d.position]
            if sites:
                out.append((sites[0], d))
        return out

    def repeats_prior_import(self, b: RunBinding) -> bool:
        """Whether import binding `b` repeats the import of its name right
        before it, so binds the same object. A star import between them may
        export the name, which the bindings cannot tell: not a repeat."""
        bound = self.of(b.name)
        k = next(i for i, other in enumerate(bound) if other is b)
        prior = bound[k - 1] if k > 0 else None
        return (prior is not None and prior.kind is RunBindingKind.IMPORT
                and prior.target == b.target)

    def held_binding(self, name: str) -> RunBinding | None:
        """The binding of `name` the module's statements leave, imports
        aside: its definition, else its first other binding."""
        gone = max((d.position for d in self.deletions if d.name == name and d.certain),
                   default=(0, 0))
        held = [b for b in self._by_name.get(name, ())
                if b.kind not in (RunBindingKind.IMPORT, RunBindingKind.STAR)
                and b.position > gone]
        return next((b for b in held if b.kind in _DEFINING), held[0] if held else None)

    def held_kind(self, name: str) -> OwnKind | None:
        """What `held_binding` makes `name`: its definition's kind, else a
        function a block defines, a variable, or a bare declaration."""
        b = self.held_binding(name)
        if b is None:
            return OwnKind.DECLARED if name in self._declared else None
        if b.kind is RunBindingKind.TYPE_ALIAS:
            return OwnKind.ALIAS
        if b.def_loc is not None or isinstance(b.stmt.node, TpyFunction):
            return OwnKind.FUNCTION
        return (OwnKind.CLASS if b.kind is RunBindingKind.DEFINITION
                else OwnKind.VARIABLE)

    def held_names(self) -> set[str]:
        return {name for name in self._by_name.keys() | self._declared
                if self.held_kind(name) is not None}

    def of(self, name: str) -> list[RunBinding]:
        """The bindings of `name`, star imports included, in source order."""
        own = self._by_name.get(name, [])
        stars = self._by_name.get("*", [])
        if not stars:
            return own
        return sorted([*own, *stars], key=lambda b: b.index)


def _defines(b: RunBinding) -> bool:
    return b.kind in _DEFINING or b.def_loc is not None


def written_bindings(module: TpyModule) -> ModuleBindings:
    """The bindings of `module` as written: built at the first call, which
    comes after discovery (it resolves a relative import's module,
    `ImportRecord.from_module`) and before sema rewrites any statement."""
    table = module.bindings_written
    if table is None:
        table = module.bindings_written = ModuleBindings(module.run_statements)
    return table


def reached_bindings(module: TpyModule) -> ModuleBindings:
    """The bindings of `module` reached at import, after sema's rewrites
    (dead arms cleared, short-circuits folded, call macros expanded): built
    at the first call, the run of the imports after every body (or after
    the body that failed)."""
    table = module.bindings_reached
    if table is None:
        table = module.bindings_reached = ModuleBindings(module.run_statements)
    return table
