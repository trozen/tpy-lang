"""What each module-level name of a module is bound to while CPython runs the
program's imports: every binding event, in order (`ModuleRun.names`). The
import run (`import_order.ImportRun`) writes it."""
from __future__ import annotations

import math
from bisect import bisect_left
from dataclasses import dataclass, field
from enum import Enum
from typing import Callable

from .parse.nodes import (
    AllUpdate, RunStatement, SourceLocation, TpyFunction, TpyProtocol, TpyRecord,
)
from .run_bindings import statement_at


class OriginKind(Enum):
    """How a name came to be bound in a module's namespace."""
    # A statement that runs unconditionally.
    BOUND = "bound"
    # A compound statement (`if`, `for`, `try`, ...), which may not bind
    # it: taken as bound from its step, so an untaken branch never warns.
    UNCERTAIN = "uncertain"
    # A submodule, bound on its package once it finishes: part of the import,
    # not a binding the package writes.
    SUBMODULE = "submodule"
    # A module-level `del`, which leaves the name unbound.
    DELETED = "deleted"


@dataclass(frozen=True)
class Origin:
    """One binding of a name: at global step `step`, by run statement
    `stmt` of the namespace's module (None for a submodule's attachment);
    `module` is the module the name is bound to, when it is one. `source`:
    for a from-import or star copy, the (module, name) it copies (`c.d` for an
    `import a.b.c.d as m` that finds no module at `c`)."""
    kind: OriginKind
    step: int
    stmt: RunStatement | None
    module: str | None = None
    source: tuple[str, str] | None = None
    # A copy of a binding a compound statement made: which object it is, the
    # run cannot tell.
    uncertain: bool = False
    # A copy of a name that may not have been bound, or a `del` a compound
    # statement makes.
    optional: bool = False

    @property
    def in_block(self) -> bool:
        """Whether a compound statement made it, or what it copies."""
        return self.uncertain or self.kind is OriginKind.UNCERTAIN

    @property
    def may_not_run(self) -> bool:
        return self.optional or self.kind is OriginKind.UNCERTAIN


@dataclass(eq=False)
class ModuleRun:
    """A program module as the interpreter runs it."""
    name: str
    statements: list[RunStatement]
    # The global step each run statement starts at, in order.
    steps: list[int] = field(default_factory=list)
    names: dict[str, list[Origin]] = field(default_factory=dict)
    # A name only a bare declaration (`x: T`) names: (declarer, statement).
    # Kept beside `names`, as a declaration binds nothing.
    declared: dict[str, tuple[str, RunStatement]] = field(default_factory=dict)
    # The names a function that ran its `def` writes (`global_names_in`),
    # kept beside `names`, as the write runs at no known step; and the
    # functions whose writes are not in it yet, their bodies being walked
    # only where a read depends on them.
    written_later: set[str] = field(default_factory=set)
    unwalked: list[TpyFunction] = field(default_factory=list)
    # The imports that took a submodule of the module: (reader, line, name,
    # what it bound, `listed`): a macro may add a write that unsettles one.
    submodule_imports: list[tuple[str, int | None, str, Origin, bool]] = field(
        default_factory=list)
    # `__all__` as it stands, and each update with the step it ran at.
    all_value: list[str] | None = None
    # `__all__` stands at a value that is not a literal.
    all_unknown: bool = False
    all_updates: list[tuple[int, AllUpdate, RunStatement]] = field(
        default_factory=list)
    start: int = 0
    finish: int | None = None
    is_package: bool = False
    # While the module's imports are discovered: discovers module `name`, or
    # the package `name` of it, for an import of module `target`.
    load: 'Callable[[str, str], None] | None' = None

    def __post_init__(self) -> None:
        self._starts = [(s.loc.line, s.loc.column) for s in self.statements]

    def bound(self, name: str, step: int | None = None) -> Origin | None:
        """The binding of `name` in force before `step` (now, when None)."""
        held = self.names.get(name, ())
        end = len(held) if step is None else bisect_left(held, step, key=lambda o: o.step)
        for i in range(end - 1, -1, -1):
            if held[i].kind is not OriginKind.DELETED:
                return held[i]
            if not held[i].optional:
                return None
        return None

    def submodule(self, name: str, step: int | None = None) -> str | None:
        """The submodule of that name, when `name` is bound to it last (before
        `step`): by its import, or by a statement that copied it back, as a
        star of a module that imports it does."""
        held = self.bound(name, step)
        return (held.module if held is not None and held.module == f"{self.name}.{name}"
                else None)

    def submodules(self) -> set[str]:
        """The names `submodule` answers."""
        return {name for name in self.names if self.submodule(name) is not None}

    def was_submodule(self, name: str) -> bool:
        """Whether `name` was the submodule of that name at any time."""
        return any(o.module == f"{self.name}.{name}" for o in self.names.get(name, ()))

    def taken(self, stmt: RunStatement, name: str) -> Origin | None:
        """What import statement `stmt` bound `name` to."""
        return next((o for o in reversed(self.names.get(name, ())) if o.stmt is stmt), None)

    def may_find(self, name: str, first: float, last: float = math.inf) -> list[Origin | None]:
        """What a read of `name` that runs at a step from `first` to `last`
        may find, in the order it came to be; None: nothing bound."""
        found: list[Origin | None] = [None]
        for origin in self.names.get(name, ()):
            if origin.step >= last:
                break
            if origin.step < first and not origin.may_not_run:
                found = []
            found.append(None if origin.kind is OriginKind.DELETED else origin)
        return found

    def may_be_unbound(self, name: str) -> bool:
        """Whether only statements that may not have run bind `name` now."""
        return None in self.may_find(name, math.inf)

    def runs_from(self, loc: SourceLocation, deferred: bool) -> int:
        """The first step a read at `loc` may run at: the start of its
        statement, or, `deferred` in a def or class, the end of that."""
        k = self.statement_at(loc)
        if k is None:
            # Text a macro quoted has the lines of the quote.
            return self.start
        if deferred and isinstance(self.statements[k].node, (TpyFunction, TpyRecord, TpyProtocol)):
            return self.steps[k + 1] if k + 1 < len(self.steps) else self.finish
        return self.steps[k]

    def statement_at(self, loc: SourceLocation) -> int | None:
        """The index of the run statement whose span holds `loc`."""
        return statement_at(self.statements, self._starts, loc)
