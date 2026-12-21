"""The names each top-level statement of a module binds when CPython runs
it (`TpyModule.run_statements`), in source order.
"""
from __future__ import annotations

import bisect
from dataclasses import dataclass
from enum import Enum

from .identity_map import IdentityMap
from .parse.nodes import (
    ImportRecord, RunStatement, SourceLocation, TpyBreak, TpyContinue, TpyDelVar,
    TpyEnum, TpyExpr, TpyForEach, TpyFunction, TpyIf,
    TpyProtocol, TpyRecord, TpyWhile, bound_names_in, defs_in,
    TpyNamedExpr, TpyStmt, TpyVarDecl, sure_walrus_targets, walk_body_stmts,
    walk_expr_tree, walrus_bindings, written_names,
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
    if record.from_module is None:
        # `import a.b` binds `a` to module `a`; `import a.b as m` binds
        # `m` to `a.b`.
        return [RunBinding(alias or dotted.split(".")[0], index, stmt,
                           RunBindingKind.IMPORT,
                           target=ImportTarget(
                               dotted if alias else dotted.split(".")[0]))
                for dotted, alias in record.modules]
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


def _skips_rest(loop: TpyStmt) -> bool:
    """Whether a `break` / `continue` in `loop` may skip the rest of a
    block of it."""
    found = False

    def on_stmt(s: TpyStmt) -> None:
        nonlocal found
        found = found or isinstance(s, (TpyBreak, TpyContinue))

    walk_body_stmts([loop], lambda e: None, on_stmt)
    return found


def _held_after(stmts: list[TpyStmt], held: frozenset[str]) -> frozenset[str]:
    """The names `stmts` may leave bound, `held` bound before them: a `del`
    unbinds, an `if` holds what either arm may, a loop what running its
    body none or some times may. A statement whose flow may skip a `del`
    -- a `try`, `with` or `match`, a loop with a `break` / `continue` --
    holds every name it binds."""
    for st in stmts:
        if isinstance(st, TpyDelVar):
            held = held - set(st.names)
            continue
        if isinstance(st, (TpyIf, TpyWhile, TpyForEach)) and not (
                isinstance(st, (TpyWhile, TpyForEach)) and _skips_rest(st)):
            held = held | {ne.target for ne in walrus_bindings(st)}
            if isinstance(st, TpyIf):
                held = (_held_after(st.then_body, held)
                        | _held_after(st.else_body, held))
            else:
                head = {st.var} if isinstance(st, TpyForEach) else set()
                ran = held | _held_after(st.body, held | head)
                held = _held_after(st.orelse, ran)
            continue
        held = held | set(bound_names_in([st], held_after=True))
    return held


def _first_def_sites(stmt: TpyStmt) -> dict[str, SourceLocation]:
    """The first `def` of each name in compound statement `stmt`, in source
    order. A `del` does not end one: a module-level definition stays."""
    defs: dict[str, SourceLocation] = {}
    for func in defs_in([stmt]):
        prior = defs.get(func.name)
        # A `try` lists its `else` before its handlers.
        if func.loc is not None and (prior is None or (
                func.loc.line, func.loc.column) < (prior.line, prior.column)):
            defs[func.name] = func.loc
    return defs


def statement_deletions(index: int, stmt: RunStatement) -> list[RunBinding]:
    """The module-level `del`s run statement `stmt` holds, in its order. A
    function body's `del` of a `global` name is sema's to judge."""
    node = stmt.node
    if not isinstance(node, list):
        return []
    dels: list[TpyDelVar] = []
    walk_body_stmts(node, lambda e: None, lambda s: (
        dels.append(s) if isinstance(s, TpyDelVar) else None))
    return [RunBinding(name, index, stmt, RunBindingKind.DELETION, node=d)
            for d in dels for name in d.names]


def statement_bindings(index: int, stmt: RunStatement) -> list[RunBinding]:
    """The names run statement `stmt` (the module's `index`-th) binds,
    in its order."""
    node = stmt.node
    if isinstance(node, ImportRecord):
        return import_bindings(index, stmt, node)
    if isinstance(node, str):
        return [RunBinding(node, index, stmt, RunBindingKind.TYPE_ALIAS)]
    if isinstance(node, list):
        out: list[RunBinding] = []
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
                    RunBindingKind.ASSIGNMENT if s.init is not None
                    else RunBindingKind.DECLARATION, node=s))
                continue
            compound = bool(s.sub_bodies())
            unsure, unbound = (walrus_outcome(s) if not compound
                               else (set(), set()))
            defs = _first_def_sites(s) if compound else {}
            if compound:
                # A name the statement binds and then deletes is not held.
                unbound = unbound | (set(bound_names_in([s], held_after=True))
                                     - _held_after([s], frozenset()) - defs.keys())
            out.extend(RunBinding(name, index, stmt,
                                  RunBindingKind.ASSIGNMENT,
                                  not compound and name not in unsure,
                                  node=s, def_loc=defs.get(name))
                       for name in bound_names_in([s], held_after=True)
                       if name not in unbound)
        return out
    if node is None or not hasattr(node, "name"):
        return []
    return [RunBinding(node.name, index, stmt, RunBindingKind.DEFINITION)]


def binding_of(stmt: RunStatement, name: str) -> RunBinding | None:
    """The binding of `name` run statement `stmt` makes, if it makes one."""
    return next((b for b in statement_bindings(0, stmt) if b.name == name), None)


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


_DEFINING = (RunBindingKind.DEFINITION, RunBindingKind.TYPE_ALIAS,
             RunBindingKind.IMPORT)


@dataclass
class ModuleBindings:
    """Every binding a module's top-level statements make but a bare
    annotation's, in source order and by name (a star import's under
    "*")."""
    statements: list[RunStatement]

    def __post_init__(self) -> None:
        self._starts = [(s.loc.line, s.loc.column) for s in self.statements]
        self._in_order = [b for k, stmt in enumerate(self.statements)
                          for b in statement_bindings(k, stmt)
                          if b.kind is not RunBindingKind.DECLARATION]
        self.deletions: list[RunBinding] = [b for k, stmt in enumerate(self.statements)
                                            for b in statement_deletions(k, stmt)]
        self._by_name: dict[str, list[RunBinding]] = {}
        for b in self._in_order:
            self._by_name.setdefault(b.name, []).append(b)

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

    def of(self, name: str) -> list[RunBinding]:
        """The bindings of `name`, star imports included, in source order."""
        own = self._by_name.get(name, [])
        stars = self._by_name.get("*", [])
        if not stars:
            return own
        return sorted([*own, *stars], key=lambda b: b.index)


def _defines(b: RunBinding) -> bool:
    return b.kind in _DEFINING or b.def_loc is not None
