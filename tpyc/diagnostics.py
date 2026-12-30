"""
TurboPython Compiler Diagnostics

Neutral diagnostics module used by both the parse/resolve and sema/analyze
phases. Sits upstream of both so neither layer needs to reach into the
other for error classes.

Only depends on `.typesys` (for `TpyType` in `Scope`), `.namespace` (for
`Blocked`, what `Scope.lookup` shares with the namespace lookup) and
`.parse` (for `TpyExpr`, `SourceLocation` in `Diagnostic` /
`SemanticError`). All are base modules. No reverse dependency at RUNTIME
-- the one exception is `format_diagnostics`, whose driver parameter types
(`Compiler`, `CompiledModule`) name the module that imports this one, so
they are spelled under `TYPE_CHECKING` and stay out of the import graph.
"""

from __future__ import annotations
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Optional, TYPE_CHECKING

from .typesys import TpyType
from .namespace import Blocked
from .parse import TpyExpr, SourceLocation

if TYPE_CHECKING:
    # `compiler` imports this module (through sema), so the driver types the
    # diagnostic walk names are only reachable to a type checker.
    from collections.abc import Callable, Iterable, Mapping
    from .namespace import Namespace

    from .compiler import CompiledModule, Compiler


class DiagnosticLevel(Enum):
    """Severity level of a compiler diagnostic."""
    ERROR = "error"
    WARNING = "warning"


OPTIONAL_NONE_ACCESS_WARNING = (
    "Potential None access on optional value; generated code adds runtime null check. "
    "Use 'if x is not None' or 'assert x is not None' to prove safety and remove this warning."
)

def not_assigned_message(name: str) -> str:
    """The definite-assignment error for a read of `name` some path
    reaches with no binding of it."""
    return f"variable '{name}' may not be assigned at this point"


OPTIONAL_VALUE_TRUTHINESS_WARNING = (
    "Truthiness check on optional value may also exclude falsy non-None values; "
    "use 'is not None' for None-only checks."
)

# Remediation hint appended to "copies X into field/container/owned storage,
# but X is non-copyable" errors. Listed in preference order: the idiomatic
# fix (Own for ownership transfer), then explicit copy() for the rare case
# a copy is genuinely wanted, then a reminder that last-use is already moved.
NOCOPY_REMEDIATION_HINT = (
    " (use Own[...] to transfer ownership, copy() if a copy is truly intended, "
    "or let auto-move apply at last use)"
)
# The same remedies for a read no auto-move applies to: one that runs once
# per item (a comprehension's element, filter or later source), never a last
# use, or a last use whose sink copies all the same.
NOCOPY_NO_AUTO_MOVE_HINT = (
    " (use Own[...] to transfer ownership, or copy() if a copy is truly "
    "intended)"
)

# The same remedies at an owning element slot for a container whose type
# has no consuming `__iter__`: it is never handed over, last use or not.
def nocopy_never_handed_over_hint(container: object) -> str:
    return (" (use Own[...] to transfer ownership, or copy() if a copy is "
            f"truly intended; '{container}' has no consuming __iter__ to "
            "hand its elements over)")


# The remedy of a non-copyable copy error for a readonly object, which its
# holder never gives away: neither a transfer nor a copy reaches it.
NOCOPY_READONLY_HINT = (
    " (a readonly object is never given away, and this one has no copy)"
)
# Why a readonly object with no copy never reaches an owning slot.
READONLY_NEVER_MOVED = ("A readonly object is never moved out, and this one "
                        "cannot be copied: it can only be borrowed")
# A consuming method's field read that does not move is a borrow: it moves
# only at the receiver's own last use, not at a last use of the field.
CONSUMING_FIELD_MOVE_NOTE = (
    "a field of a consuming method's `self` moves only at the last use of "
    "`self`, where nothing can still read it"
)
CONSUMING_FIELD_COPY_CLAUSE = ", or move it at the last use of `self`"

# The remedy of an element copy out of a named container.
ITERABLE_LVALUE_COPY_HINT = ("use copy_iter() to make this explicit "
                             "(or copy() to copy the entire container)")
# The same remedy at an owning slot whose protocol has members beyond
# iteration (`__len__`): an iteration adapter answers none of them, so only a
# copy of the whole container is handed over.
CONTAINER_COPY_HINT = "use copy() to make this explicit"


def nocopy_container_elem_error(typ: object, kind: str) -> str:
    """Error message for `@nocopy` types used as set elements or dict keys.

    `kind` is "set element" or "dict key". Hash-table-backed `ordered_set` /
    `ordered_map` index entries via `std::pair<const K, ...>`, which requires
    copy-constructible K -- @nocopy types can't satisfy that.
    """
    return (
        f"Type '{typ}' is non-copyable and cannot be used as a {kind}; "
        f"{kind}s must be copy-constructible"
    )


@dataclass
class Diagnostic:
    """A compiler diagnostic (error or warning)."""
    level: DiagnosticLevel
    message: str
    loc: SourceLocation | None = None

    def format(self, filename: str = "<unknown>",
               path_name: Callable[[Path], str] | None = None) -> str:
        """Format diagnostic with file:line prefix.

        A location that carries its own file (e.g. a frontend plugin's
        diagnostics, which point into the DSL source) wins over the
        caller-supplied fallback name; `path_name` spells that file the
        way the caller spells a module's source."""
        if self.loc:
            name = filename
            if self.loc.file:
                name = (path_name(Path(self.loc.file)) if path_name is not None
                        else self.loc.file)
            return (f"{name}:{self.loc.line}: {self.level.value}: "
                    f"{self.message}{self.loc.note()}")
        return f"{filename}: {self.level.value}: {self.message}"


def distinct_diagnostics(diagnostics: Iterable[Diagnostic]) -> list[Diagnostic]:
    """The diagnostics without exact repeats, each kept at its first
    occurrence: what a module reports.

    A body analyzed more than once reports its diagnostics once. Bodies are
    cloned wherever one source construct expands into several ordinary ones
    -- `except (A, B):` into one handler per type, `@auto_readonly` into a
    mutable/const method pair, a function macro's fragment into several
    generic bodies -- so each clone re-analyzes the same lines. The stored
    list keeps every repeat until the workspace step has promoted each one
    by identity (`apply_own_copy_verdicts`)."""
    seen: set[tuple[object, ...]] = set()
    kept: list[Diagnostic] = []
    for d in diagnostics:
        loc = d.loc
        key = ((d.level, d.message, loc.file, loc.line, loc.column, loc.macros)
               if loc else (d.level, d.message))
        if key in seen:
            continue
        seen.add(key)
        kept.append(d)
    return kept


def insert_in_source_order(diagnostics: list[Diagnostic], diagnostic: Diagnostic,
                           start: int = 0) -> None:
    """Add a diagnostic a later phase found to a module's list (from index
    `start` on), ahead of the first one on a later line, so a reader sees
    the module's diagnostics in source order whichever phase found them. A
    diagnostic with no line goes last."""
    line = diagnostic.loc.line if diagnostic.loc is not None else None
    if line is not None:
        for index in range(start, len(diagnostics)):
            existing = diagnostics[index]
            if existing.loc is not None and existing.loc.line > line:
                diagnostics.insert(index, diagnostic)
                return
    diagnostics.append(diagnostic)


def format_diagnostics(
        compiler: 'Compiler', modules: 'Iterable[CompiledModule]', *,
        prog_name: str = "tpyc",
        source_name: 'Callable[[Path], str] | None' = None,
) -> list[tuple[Diagnostic, str]]:
    """Every diagnostic of one compilation, paired with its formatted line,
    in the canonical order: the compiler driver's own first (named
    `prog_name`), then each module's analyzer in `modules` order.

    The order and the per-diagnostic filename are the whole point -- the CLI
    and the test harness must report the same lines for the same compile, and
    when they drifted a rejected case read as a case that had lost its
    warnings. `source_name(path) -> str` overrides the default (`path.name`)
    for a caller that names sources differently (the CLI prints a path
    relative to cwd, or `<stdin>`); it names a module's source and the file a
    diagnostic's location carries alike.

    Pairs rather than strings: a caller that must branch per diagnostic
    (abort on an error, defer a warning) reads the level off the object
    instead of parsing it back out of the text. `modules` is passed in
    because the caller knows which set it means -- the modules a successful
    compile returned, or the ones a failed compile got through.
    """
    path_name = source_name if source_name is not None else _base_name
    out: list[tuple[Diagnostic, str]] = []
    out.extend((d, d.format(prog_name, path_name)) for d in compiler.diagnostics)
    for module in modules:
        if module.analyzer is None:
            continue
        name = path_name(module.path)
        out.extend((d, d.format(name, path_name))
                   for d in shown_diagnostics(module))
    return out


def as_shown(diagnostic: Diagnostic, module: 'CompiledModule') -> Diagnostic:
    """A diagnostic of the analyzed `module` as every printer gives it: with
    the names macros generated told as the macros call them."""
    assert module.analyzer is not None
    return Diagnostic(diagnostic.level, *module.analyzer.name_allocator.shown(
        diagnostic.message, diagnostic.loc))


def shown_diagnostics(module: 'CompiledModule') -> list[Diagnostic]:
    """What a printer gives of the analyzed `module`: repeats are told once
    shown, as the clones of one body each have a generated name of their
    own for what the macro calls one thing."""
    assert module.analyzer is not None
    return distinct_diagnostics(as_shown(d, module)
                                for d in module.analyzer.diagnostics)


def _base_name(path: Path) -> str:
    return path.name


class SemanticError(Exception):
    """Error raised during resolve or sema phases."""
    def __init__(self, message: str, loc: SourceLocation | None = None,
                 filename: str | None = None):
        self.message = message
        self.loc = loc
        self.filename = filename
        super().__init__(message)

    def format(self, filename: str = "<unknown>") -> str:
        """Format error with file:line prefix."""
        name = self.filename or filename
        if self.loc:
            return (f"{name}:{self.loc.line}: error: {self.message}"
                    f"{self.loc.note()}")
        return f"{name}: error: {self.message}"


class NotSupportedYet(SemanticError):
    """`what`, a noun phrase, is valid Python that the compiler has no code
    for yet, not something wrong in a program."""
    def __init__(self, what: str, loc: SourceLocation | None = None):
        super().__init__(f"compiling {what} is not supported yet", loc)


class TypeMismatchError(SemanticError):
    """A value of another type than its slot's: `pair` is the two types as
    the message spells them, for a caller that words the refusal its own
    way."""
    def __init__(self, message: str, loc: SourceLocation | None,
                 pair: tuple[str, str]):
        super().__init__(message, loc)
        self.pair = pair


class AmbiguousOverloadError(SemanticError):
    """A call whose overloads tie (`ambiguous_overload_text`): refused at
    every position, a box's test of the value included."""


@dataclass
class Scope:
    """A scope containing variable bindings. `namespace` is the namespace
    region a loop body opens alongside the scope: what the body binds only
    there (a walrus target, a handler-only name) is harvested from it."""
    parent: Optional[Scope] = None
    bindings: dict[str, TpyType] = field(default_factory=dict)
    depth: int = field(init=False)
    namespace: Optional['Namespace'] = field(default=None, repr=False,
                                             compare=False)
    # A comprehension's or lambda's scope: what it binds is the
    # expression's own, never a binding of the enclosing function's body.
    expression: bool = False
    # The binding identity a read here resolves to
    # (`read_binding.resolve_read`): the binding site node of each name
    # it binds there -- a for statement, a loop-head unpack or a
    # comprehension clause, and for its block a `with` item, an `except`
    # handler or a `match` case -- the lambda whose parameters it binds,
    # and whether it is a nested def's root (a binding found past it is
    # captured).
    binders: dict[str, object] = field(default_factory=dict, repr=False,
                                       compare=False)
    lambda_node: object = field(default=None, repr=False, compare=False)
    function_root: bool = False
    # A nested def's root: the enclosing function and the names its body
    # declares `global` and binds, against which a read past the root
    # resolves the binding it captures.
    outer_function: object = field(default=None, repr=False, compare=False)
    outer_globals: frozenset[str] = field(default=frozenset(), repr=False,
                                          compare=False)
    outer_bound: frozenset[str] = field(default=frozenset(), repr=False,
                                        compare=False)
    # A function root's local names, as on its namespace
    # (`Namespace.barrier`): a lookup of one that no binding reaches yet
    # stops here.
    barrier: 'Mapping[str, SourceLocation | None] | None' = field(
        default=None, repr=False, compare=False)

    def __post_init__(self) -> None:
        self.depth = (self.parent.depth + 1) if self.parent else 0

    def lookup(self, name: str) -> 'TpyType | Blocked | None':
        return self.lookup_owned(name)[0]

    def lookup_owned(self, name: str
                     ) -> 'tuple[TpyType | Blocked | None, Scope | None]':
        """`lookup`, with the scope that answered it: the one binding the
        name, or the function root whose barrier stopped the walk
        (`Namespace.lookup_owned`)."""
        scope: Optional[Scope] = self
        while scope is not None:
            if name in scope.bindings:
                return scope.bindings[name], scope
            if scope.barrier is not None and name in scope.barrier:
                return Blocked(name, scope, scope.barrier), scope
            scope = scope.parent
        return None, None

    def bound_type(self, name: str) -> Optional[TpyType]:
        """The type a binding that reaches here gives `name`: `lookup`
        without the `Blocked` answer, for a caller that asks only what a
        binding it already knows of holds."""
        found = self.lookup(name)
        return None if isinstance(found, Blocked) else found

    def body_reads(self, names: Iterable[str]) -> tuple[str, ...]:
        """Those of `names` a closure created in this scope reads from the
        enclosing function body's own binding, not from one a comprehension
        or lambda around the closure makes."""
        reads: list[str] = []
        for name in names:
            _found, owner = self.lookup_owned(name)
            if owner is None or not owner.expression:
                reads.append(name)
        return tuple(reads)

    def define(self, name: str, typ: TpyType) -> None:
        self.bindings[name] = typ

    def push_binder(self, name: str, binder: object) -> object:
        """Make `binder` the site a read of `name` here resolves to; the
        binder it replaces is returned for `pop_binder`."""
        prev = self.binders.get(name)
        self.binders[name] = binder
        return prev

    def pop_binder(self, name: str, prev: object) -> None:
        """End the block `push_binder` opened: `prev` resolves again."""
        if prev is None:
            self.binders.pop(name, None)
        else:
            self.binders[name] = prev

    def set_existing(self, name: str, typ: TpyType) -> bool:
        """Update an existing binding at the level where it was defined.

        Walks up the parent chain and rewrites the binding in-place at the
        owning scope. Returns True on update, False if the name was not bound.
        """
        found, owner = self.lookup_owned(name)
        if owner is None or isinstance(found, Blocked):
            return False
        owner.bindings[name] = typ
        return True

    def all(self) -> dict[str, TpyType]:
        """Return all bindings in this scope (not including parent)."""
        return dict(self.bindings)


class TypedExpr:
    """Expression annotated with its type."""
    def __init__(self, expr: TpyExpr, typ: TpyType):
        self.expr = expr
        self.type = typ


def linked_def_refusal(macro: str, def_name: str | None, link: str) -> str:
    """The message for macro output carrying a def with a link the compiler
    derives only from declarations (`take_over`): `macro` is the macro
    as its other errors name it, `def_name` the def's written name (None for
    a name the compiler made), `link` `"overload"` or `"readonly"`."""
    what = f"'{def_name}'" if def_name is not None else "a generated function"
    article, decorator = (("an", "@overload") if link == "overload"
                          else ("a", "@auto_readonly"))
    return (f"macro '{macro}' sets {article} {link} link on {what}; write "
            f"{decorator} on the def in the quoted source instead")
