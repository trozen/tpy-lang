"""The names each top-level statement of a module binds when CPython runs
it (`TpyModule.run_statements`), in source order.
"""
from __future__ import annotations

import bisect
from dataclasses import dataclass, field
from enum import Enum

from .parse.nodes import (
    ImportRecord, RunStatement, SourceLocation, TpyBreak, TpyContinue, TpyDelVar,
    TpyExpr, TpyForEach, TpyFunction, TpyIf, TpyWhile, bound_names_in,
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
    statement node binding it, inside a run statement holding several."""
    name: str
    index: int
    stmt: RunStatement
    kind: RunBindingKind
    certain: bool = True
    target: ImportTarget | None = None
    node: TpyStmt | None = None

    @property
    def line(self) -> int:
        loc = getattr(self.node, "loc", None)
        return loc.line if loc is not None else self.stmt.line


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
            if compound:
                # A name the statement binds and then deletes is not held.
                unbound = unbound | (set(bound_names_in([s], held_after=True))
                                     - _held_after([s], frozenset()))
            out.extend(RunBinding(name, index, stmt,
                                  RunBindingKind.ASSIGNMENT,
                                  not compound and name not in unsure,
                                  node=s)
                       for name in bound_names_in([s], held_after=True)
                       if name not in unbound)
        return out
    if node is None or not hasattr(node, "name"):
        return []
    return [RunBinding(node.name, index, stmt, RunBindingKind.DEFINITION)]


@dataclass
class ModuleBindings:
    """Every binding a module's top-level statements make, by name in
    source order, star imports apart."""
    statements: list[RunStatement]
    by_name: dict[str, list[RunBinding]] = field(default_factory=dict)
    stars: list[RunBinding] = field(default_factory=list)

    def __post_init__(self) -> None:
        self._starts = [(s.loc.line, s.loc.column) for s in self.statements]
        for k, stmt in enumerate(self.statements):
            for b in statement_bindings(k, stmt):
                if b.kind is RunBindingKind.STAR:
                    self.stars.append(b)
                elif b.kind is not RunBindingKind.DECLARATION:
                    self.by_name.setdefault(b.name, []).append(b)

    def statement_at(self, loc: SourceLocation) -> int | None:
        return statement_at(self.statements, self._starts, loc)

    def runs_at_import(self, index: int) -> bool:
        """Whether run statement `index` runs its body when the module is
        imported -- a `def`'s body runs only when it is called."""
        return not isinstance(self.statements[index].node, TpyFunction)

    def of(self, name: str) -> list[RunBinding]:
        """The bindings of `name`, star imports included, in source order."""
        own = self.by_name.get(name, [])
        if not self.stars:
            return own
        return sorted([*own, *self.stars], key=lambda b: b.index)
