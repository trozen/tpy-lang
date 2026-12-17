"""Managed compiler facts: one provider, published once, at a named seal.

A managed fact is an attribute of an info object (`RecordInfo.is_nocopy`,
`FunctionInfo.may_interrupt`, `ModuleInfo.has_runtime_init`) that one
provider function computes and publishes once. It is declared on its owner
class with `@fact` over a bodyless method -- the method's name is the
attribute, its return annotation the value type, its docstring the doc --
and its provider names it with `@provides(Owner.attr, ...)`. Readers keep
reading the plain attribute: a published fact lives in the instance
`__dict__`, which shadows the class's `Fact` descriptor, so a read costs what
any attribute read costs. Before publication the read reaches the descriptor
and answers inside the provider's solve with its provisional value, otherwise
it raises `FactNotFinal` -- in every compile, since a reader that sees a
default where the fact is still open is a compiler bug.

The model and its rules are in docs/ARCHITECTURE.md ("Fact model"); the list
of facts is docs/FACTS.md, generated from the registry (`tpyc/facts/doc.py`).
"""

from __future__ import annotations

import ast
import enum
import importlib
import inspect
import os
import sys
import threading
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Generic, TypeVar, overload

from ..compilation_context import get_current_compiler
from ..identity_map import IdentityMap, IdentitySet
from ..layers import layer_of_module
from ..scc import strongly_connected_components

# Test mode: the write guard on managed attributes, the provider-identity
# check on publish and the trait-query guard. Read once at import, so an
# ordinary compile pays nothing.
FACT_CHECKS = os.environ.get("TPY_FACT_CHECKS") == "1"

T = TypeVar("T")
F = TypeVar("F", bound=Callable[..., Any])


class FactError(Exception):
    """A broken fact invariant: an internal compiler error. Deliberately
    neither an AttributeError (a `getattr` default would turn it into a
    silent default) nor a SemanticError (a sema handler would report it as a
    user diagnostic); a handler that converts exceptions re-raises it."""


class FactNotFinal(FactError):
    """A managed fact was read before its provider published it: `fact` of
    `subject`, when the read was of a declared fact."""

    def __init__(self, message: str, fact: 'Fact[Any] | None' = None,
                 subject: Any = None) -> None:
        super().__init__(message)
        self.fact = fact
        self.subject = subject


class FactInvariantError(FactError):
    """A managed fact was published twice, written outside its provider, or
    declared with a second provider or one outside sema / the driver."""


class Seal(enum.Enum):
    """Where a fact is final: an analyzer phase point (its `phase`, the
    `sema.context.PHASE_*` a module completes there), per module or import
    component, or `WORKSPACE`, once per compilation."""

    TYPES = ("types", 2)
    SIGNATURES = ("signatures", 3)
    # The module's bodies are macro-expanded and the facts decided on the
    # expanded tree are published (`close_component` steps 1-3). The driver
    # runs each step for every member of an import component before the
    # next step, so in a cycle every member passes this seal before any
    # member's body analysis starts: a body reads a peer's expanded facts
    # final, with no provisional value.
    EXPANDED = ("expanded", 4)
    BODIES = ("bodies", 5)
    PHASE2 = ("phase2", 6)
    WORKSPACE = ("workspace", None)

    def __init__(self, label: str, phase: int | None) -> None:
        self.label = label
        self.phase = phase

    @classmethod
    def at_phase(cls, phase: int) -> 'Seal | None':
        return next((s for s in cls if s.phase == phase), None)


class Kind(enum.Enum):
    DERIVED = "derived"       # solved from declarations at the `types` seal
    EXPANDED = "expanded"     # decided on the macro-expanded tree
    BODY = "body"             # a summary of one analyzed body
    FIXPOINT = "fixpoint"     # a least fixed point over an import component
    WORKSPACE = "workspace"   # decided once per compilation


# Every declared fact by name ("record.nocopy"), filled as the owner classes
# are created (`Fact.__set_name__`).
FACTS: dict[str, 'Fact[Any]'] = {}


class Fact(Generic[T]):
    """A managed fact: a non-data descriptor on its owner class. A published
    value in the instance `__dict__` shadows it; a miss reaches `__get__`,
    which answers a solve's provisional value or raises FactNotFinal. Class
    access returns the `Fact` itself (`@provides(RecordInfo.is_nocopy)`)."""

    def __init__(self, seal: Seal, kind: Kind, doc: str, value_type: str,
                 forward_to_root: bool,
                 cycle_peer_default: Callable[[Any], Any] | None) -> None:
        self.seal = seal
        self.kind = kind
        self.doc = doc
        self.value_type = value_type
        # A FunctionInfo view reads its root's, and a publish lands there.
        self.forward_to_root = forward_to_root
        # The value a read answers on a subject of an import-cycle peer whose
        # seal has not passed yet, or None where such a read is a compiler
        # bug (BUGS.md#import-cycle-peer-record-traits).
        self.cycle_peer_default = cycle_peer_default
        self.owner: type | None = None
        self.attr = ""
        self.name = ""
        # The module and function that publish it (`@provides`).
        self.provider: str | None = None
        self.provider_function: str | None = None

    def __set_name__(self, owner: type, attr: str) -> None:
        self.owner = owner
        self.attr = attr
        self.name = f"{owner.__name__.removesuffix('Info').lower()}.{attr.removeprefix('is_')}"
        known = FACTS.get(self.name)
        assert known is None or _same_owner(known, self), (
            f"fact '{self.name}' declared twice")
        FACTS[self.name] = self

    @property
    def owner_name(self) -> str:
        return self.owner.__name__ if self.owner is not None else "?"

    @overload
    def __get__(self, obj: None, owner: type | None = None) -> 'Fact[T]': ...

    @overload
    def __get__(self, obj: object, owner: type | None = None) -> T: ...

    def __get__(self, obj: object | None, owner: type | None = None) -> Any:
        if obj is None:
            return self
        d = obj.__dict__
        if self.attr in d:      # reached only as a data descriptor (test mode)
            return d[self.attr]
        return _miss(self, obj)

    def publish(self, obj: Any, value: T) -> None:
        """Publish `value` for `obj` (its root for a forwarded fact). The
        seal instance the audit records comes from the open solve over `obj`
        or the provider's `at_seal` scope, else the fact's seal."""
        if self.forward_to_root:
            obj = obj.root
        d = obj.__dict__
        state = current_state()
        where = _where(state, self, obj)
        if self.attr in d:
            raise FactInvariantError(
                f"fact '{self.name}' of {subject_name(obj)} published twice "
                f"(at {where})")
        if FACT_CHECKS:
            _check_provider(self)
        d[self.attr] = value
        log = state.log if state is not None else None
        if log is not None:
            log.publishes.append(Publish(self, obj, value, where))


class _GuardedFact(Fact[T]):
    """Test mode (TPY_FACT_CHECKS=1): a data descriptor, so a plain
    assignment or `del` of the attribute raises instead of shadowing it. A
    store past the descriptor (through `__dict__`, `vars()` or
    `object.__setattr__`) is the token ratchet's
    (tpyc/facts/test_ratchets.py `dict_access_sites`)."""

    def __set__(self, obj: object, value: Any) -> None:
        raise FactInvariantError(
            f"fact '{self.name}' assigned outside its provider "
            f"{self.provider} ({_caller_site()})")

    def __delete__(self, obj: object) -> None:
        raise FactInvariantError(
            f"fact '{self.name}' deleted ({_caller_site()}); a published "
            f"fact is final")


def _same_owner(a: Fact[Any], b: Fact[Any]) -> bool:
    # A module imported twice (`python -m`) re-creates its classes.
    return (a.owner is not None and b.owner is not None
            and (a.owner.__module__, a.owner.__qualname__)
            == (b.owner.__module__, b.owner.__qualname__))


def fact(seal: Seal, kind: Kind, *, forward_to_root: bool = False,
         cycle_peer_default: Callable[[Any], Any] | None = None,
         ) -> Callable[[Callable[[Any], T]], Fact[T]]:
    """Declare a managed fact on its owner class, over a bodyless method:

        @fact(Seal.TYPES, Kind.DERIVED)
        def is_nocopy(self) -> bool:  # type: ignore[empty-body]
            \"\"\"The record cannot be copied: ...\"\"\"

    The method is never called: its name, return annotation and docstring
    declare the fact. mypy checks the bare method before the decorator
    replaces it and has no exemption for one, so a non-None return type
    carries `# type: ignore[empty-body]`."""
    def wrap(fn: Callable[[Any], T]) -> Fact[T]:
        doc = inspect.cleandoc(fn.__doc__ or "")
        assert doc, f"fact '{fn.__name__}' needs a docstring"
        cls = _GuardedFact if FACT_CHECKS else Fact
        return cls(seal, kind, " ".join(doc.split()),
                   str(fn.__annotations__.get("return", "")), forward_to_root,
                   cycle_peer_default)
    return wrap


# Layers a provider may live in: THIR, MIR and codegen only read facts.
PROVIDER_LAYERS = ("sema", "driver")


def provides(*facts: Fact[Any]) -> Callable[[F], F]:
    """Mark the decorated function as the one provider of `facts`. Refused
    for a second provider of a fact, or one outside sema / the driver (a
    unit test's own toy facts excepted)."""
    def wrap(fn: F) -> F:
        module = fn.__module__
        is_test = module.rsplit(".", 1)[-1].startswith("test_")
        if not is_test and layer_of_module(module) not in PROVIDER_LAYERS:
            raise FactInvariantError(
                f"{module}.{fn.__qualname__} cannot provide a fact: a provider "
                f"lives in sema or the driver, not in layer "
                f"'{layer_of_module(module)}'")
        for f in facts:
            mine = (module, fn.__qualname__)
            if f.provider is not None and (f.provider, f.provider_function) != mine:
                raise FactInvariantError(
                    f"fact '{f.name}' already provided by "
                    f"{f.provider}.{f.provider_function}; "
                    f"{module}.{fn.__qualname__} cannot provide it too")
            f.provider, f.provider_function = mine
        return fn
    return wrap


def discover_providers() -> None:
    """Import every module that calls `provides` (as a decorator, qualified
    or not, or directly), so the registry knows each fact's provider; the
    docs and the tests call it."""
    root = Path(__file__).resolve().parent.parent
    for path in sorted(root.rglob("*.py")):
        rel = path.relative_to(root)
        if (path.name.startswith("test_") or "__pycache__" in rel.parts
                or rel.parts[0] == "facts"):
            continue
        text = path.read_text()
        if "provides" not in text or not _calls_provides(ast.parse(text, str(path))):
            continue
        parts = rel.with_suffix("").parts
        if parts[-1] == "__init__":
            parts = parts[:-1]
        importlib.import_module(".".join(("tpyc", *parts)))


def _calls_provides(tree: ast.AST) -> bool:
    # `provides` under the name an import gives it (`import provides as p`).
    names = {"provides"} | {
        alias.asname for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)
        for alias in node.names if alias.name == "provides" and alias.asname}
    return any(isinstance(node, ast.Call)
               and ((isinstance(node.func, ast.Name) and node.func.id in names)
                    or (isinstance(node.func, ast.Attribute) and node.func.attr == "provides"))
               for node in ast.walk(tree))


def compiler_facts() -> list[Fact[Any]]:
    """The compiler's facts, in declaration order (a unit test's toy facts
    left out)."""
    return [f for f in FACTS.values()
            if f.owner is not None and not f.owner.__module__.rsplit(".", 1)[-1].startswith("test_")]


def facts_of(cls: type) -> dict[str, Fact[Any]]:
    """The facts declared on `cls` and its bases, by attribute."""
    return {name: value for klass in reversed(cls.__mro__)
            for name, value in vars(klass).items() if isinstance(value, Fact)}


def subject_name(obj: Any) -> str:
    qualified = getattr(type(obj), "qualified_name", None)
    if callable(qualified):
        try:
            return f"'{obj.qualified_name()}'"
        except Exception:  # a half-built info object: fall back to its name
            pass
    return f"'{obj.__dict__.get('name', '?')}'"


# -- the per-compilation fact state ------------------------------------------

@dataclass
class FactState:
    """A compilation's fact state (`Compiler.facts`): the solves in
    progress, the open trait windows, the audit log and the import-cycle
    peers. One constructor serves the real compiler and every stand-in, so
    the two cannot drift."""
    # The providers' solves in progress, innermost last (`solving`).
    solves: list['Solve'] = field(default_factory=list)
    # While `recording_fallback_reads` runs: each class whose Send / Sync a
    # trait rule answered without its TypeDef (an import-cycle peer still a
    # skeleton), with the trait, for `--explain-fact`. None otherwise.
    fallback_reads: 'list[tuple[Any, str]] | None' = None
    # The trait windows open, innermost last (`records_unsolved`).
    windows: list[str] = field(default_factory=list)
    # The audit log (`--explain-fact`, `--dump-facts`); None unless asked.
    log: 'FactLog | None' = None
    # While an import-cycle member finalizes its declarations, its peers:
    # their records' traits may be read before the peer's own `types` seal
    # and answer the fact's default (BUGS.md#import-cycle-peer-record-traits).
    cycle_peers: frozenset[str] = frozenset()
    # Providers' seal instances for publishes outside a solve (`at_seal`).
    seal_scopes: list['str | Callable[[Any], str]'] = field(default_factory=list)

    def provisional_default(self, fact: Fact[Any], obj: Any) -> 'tuple[Any] | None':
        """The allowlisted answer for a fact read before it is published, as
        a 1-tuple; None when the read is a compiler bug."""
        if (fact.cycle_peer_default is not None
                and obj.__dict__.get("defining_module") in self.cycle_peers):
            return (fact.cycle_peer_default(obj),)
        return None


_standalone = threading.local()


def current_state() -> FactState | None:
    """The active compilation's fact state, else a standalone scope's
    (`standalone_facts`), else None."""
    compiler = get_current_compiler()
    if compiler is not None:
        return compiler.facts
    stack = getattr(_standalone, "stack", None)
    return stack[-1] if stack else None


@contextmanager
def standalone_facts() -> Iterator[FactState]:
    """A fact scope for an analysis run with no compiler active (a bare
    `SemanticAnalyzer().analyze(...)`)."""
    stack = getattr(_standalone, "stack", None)
    if stack is None:
        stack = _standalone.stack = []
    state = FactState()
    stack.append(state)
    try:
        yield state
    finally:
        stack.pop()


def _require_state() -> FactState:
    state = current_state()
    if state is None:
        raise RuntimeError("No active compiler or fact scope")
    return state


# -- the provisional values of an active solve -------------------------------

class Solve:
    """A provider's group solve: provisional values of `facts` for `subjects`,
    and the subjects each evaluation read (its dependency edges). It answers
    only on the thread that opened it and only while it is open."""

    def __init__(self, facts: Iterable[Fact[Any]], subjects: Iterable[Any],
                 seed: Callable[[Any], dict[str, Any]],
                 where: 'str | Callable[[Any], str]') -> None:
        self.attrs = {f.attr: f for f in facts}
        self.subjects: list[Any] = list(IdentitySet(subjects))
        self.work: IdentityMap[Any, dict[str, Any]] = IdentityMap(
            (s, seed(s)) for s in self.subjects)
        self.current: Any = None
        self.edges: IdentityMap[Any, IdentitySet[Any]] = IdentityMap(
            (s, IdentitySet()) for s in self.subjects)
        self.where = where
        self.thread = threading.get_ident()
        self.active = True

    def answers(self) -> bool:
        return self.active and threading.get_ident() == self.thread

    def where_of(self, obj: Any) -> str:
        return self.where if isinstance(self.where, str) else self.where(obj)

    def provisional(self, obj: Any, attr: str) -> tuple[bool, Any]:
        values = self.work.get(obj)
        if values is None or attr not in self.attrs or not self.answers():
            return False, None
        if self.current is not None:
            self.edges[self.current].add(obj)
        return True, values[attr]

    def evaluate(self, subject: Any,
                 rule: Callable[[Any], dict[str, Any]]) -> bool:
        """Run `rule` for `subject` against the provisional values, recording
        what it reads; True when its values changed."""
        outer, self.current = self.current, subject
        try:
            values = rule(subject)
        finally:
            self.current = outer
        if values != self.work[subject]:
            self.work[subject] = values
            return True
        return False

    def solve(self, rule: Callable[[Any], dict[str, Any]]) -> None:
        """The least fixed point of a monotone `rule` from the seed: one
        discovery pass, then each dependency group in dependency order until
        stable, then a sweep over every subject until nothing changes. The
        edges are re-read on every evaluation, since one run of a rule can
        short-circuit past a dependency (`UnionType.is_send`)."""
        for s in self.subjects:
            self.evaluate(s, rule)
        index = IdentityMap((s, i) for i, s in enumerate(self.subjects))
        groups = strongly_connected_components(
            range(len(self.subjects)),
            lambda i: [index[t] for t in self.edges[self.subjects[i]]])
        for group in groups:
            changed = True
            while changed:
                changed = False
                for i in group:
                    changed = self.evaluate(self.subjects[i], rule) or changed
        changed = True
        while changed:
            changed = False
            for s in self.subjects:
                changed = self.evaluate(s, rule) or changed

    def publish_all(self) -> None:
        facts = list(self.attrs.values())
        for s in self.subjects:
            values = self.work[s]
            for f in facts:
                f.publish(s, values[f.attr])


@contextmanager
def solving(facts: Iterable[Fact[Any]], subjects: Iterable[Any],
            seed: Callable[[Any], dict[str, Any]],
            where: 'str | Callable[[Any], str]') -> Iterator[Solve]:
    """Open a provider's solve: while it is active, an unpublished read of
    one of `facts` on one of `subjects` answers its provisional value, on
    this thread only. `where` names the seal instance of what it publishes
    (`types[main]`), or computes it per subject."""
    solve = Solve(facts, subjects, seed, where)
    solves = _require_state().solves
    solves.append(solve)
    try:
        yield solve
    finally:
        solve.active = False
        assert solves[-1] is solve
        solves.pop()


@contextmanager
def at_seal(where: 'str | Callable[[Any], str]') -> Iterator[None]:
    """The seal instance of what a provider publishes outside a solve."""
    state = current_state()
    if state is None:
        yield
        return
    state.seal_scopes.append(where)
    try:
        yield
    finally:
        state.seal_scopes.pop()


def _where(state: FactState | None, fact: Fact[Any], obj: Any) -> str:
    if state is not None:
        for solve in reversed(state.solves):
            if solve.answers() and obj in solve.work:
                return solve.where_of(obj)
        if state.seal_scopes:
            where = state.seal_scopes[-1]
            return where if isinstance(where, str) else where(obj)
    return fact.seal.label


# -- reads before publication ------------------------------------------------

def _caller_site() -> str:
    """The first frame outside this module: the reader a FactNotFinal names."""
    f = sys._getframe(2)
    here = __file__
    while f is not None and f.f_code.co_filename == here:
        f = f.f_back
    if f is None:
        return "?"
    path = f.f_code.co_filename
    marker = os.sep + "tpyc" + os.sep
    if marker in path:
        path = "tpyc" + os.sep + path.split(marker, 1)[1]
    return f"{path}:{f.f_lineno} ({f.f_code.co_name})"


def _miss(fact: Fact[Any], obj: Any) -> Any:
    if fact.forward_to_root:
        root = obj.__dict__.get("canonical_fi")
        if root is not None and root is not obj:
            return getattr(root, fact.attr)
    state = current_state()
    if state is not None:
        for solve in reversed(state.solves):
            found, value = solve.provisional(obj, fact.attr)
            if found:
                return value
        allowed = state.provisional_default(fact, obj)
        if allowed is not None:
            return allowed[0]
    raise FactNotFinal(
        f"fact '{fact.name}' of {subject_name(obj)} read before it was "
        f"published (final at its '{fact.seal.label}' seal, provider "
        f"{fact.provider}); read at {_caller_site()}", fact, obj)


def is_published(obj: Any, fact: Fact[Any]) -> bool:
    if fact.forward_to_root:
        obj = obj.root
    return fact.attr in obj.__dict__


def forget_facts(obj: Any) -> None:
    """`obj` is a fresh copy of a subject: none of its original's published
    facts hold for it, so each is left to its provider to decide anew."""
    for f in facts_of(type(obj)).values():
        obj.__dict__.pop(f.attr, None)


def _check_provider(fact: Fact[Any]) -> None:
    """The publish comes from the registered provider function: the first
    caller outside this module is in the provider's module, and the provider
    function is among the callers that module's frames chain to (a helper it
    calls may do the publishing)."""
    f = sys._getframe(2)
    here = __file__
    while f is not None and f.f_code.co_filename == here:
        f = f.f_back
    module = f.f_globals.get("__name__") if f is not None else None
    if module == __name__ + ".testing":
        return
    publisher = f.f_code.co_qualname if f is not None else "?"
    while f is not None and f.f_globals.get("__name__") == fact.provider:
        if f.f_code.co_qualname == fact.provider_function:
            return
        f = f.f_back
    raise FactInvariantError(
        f"fact '{fact.name}' published by {module}.{publisher}, not by its "
        f"provider {fact.provider}.{fact.provider_function}")


# -- the trait window --------------------------------------------------------

def open_trait_window(name: str) -> None:
    state = current_state()
    if state is not None:
        state.windows.append(name)


def close_trait_window(name: str) -> None:
    """Close window `name`; nothing when it is not open (an error path
    after the seal)."""
    state = current_state()
    if state is not None and name in state.windows:
        del state.windows[len(state.windows) - 1 - state.windows[::-1].index(name)]


@contextmanager
def trait_window(name: str) -> Iterator[None]:
    open_trait_window(name)
    try:
        yield
    finally:
        close_trait_window(name)


# -- records not yet solved ---------------------------------------------------

def records_unsolved() -> bool:
    """Whether records are registered whose traits are not solved yet: a
    trait window is open (a module's registration up to its `types` seal, a
    builder group's) and no provider's solve is answering. The one fact both
    readers share: a marker rebuild asks no trait then
    (`typesys.substitute_inner_types`), and in test mode a trait query there
    is a compiler bug (`check_trait_query`)."""
    state = current_state()
    return (state is not None and bool(state.windows)
            and not any(s.answers() for s in state.solves))


def note_fallback_read(subject: Any, trait: str) -> None:
    """A trait rule answered `subject`'s `trait` ("send" / "sync") from the
    no-TypeDef fallback: recorded while `recording_fallback_reads` runs."""
    state = current_state()
    if state is not None and state.fallback_reads is not None:
        state.fallback_reads.append((subject, trait))


@contextmanager
def recording_fallback_reads() -> Iterator[list[tuple[Any, str]]]:
    """The classes trait rules answer from the no-TypeDef fallback inside
    the block (`note_fallback_read`), for an explanation over published
    evidence only."""
    state = current_state()
    reads: list[tuple[Any, str]] = []
    if state is None:
        yield reads
        return
    saved, state.fallback_reads = state.fallback_reads, reads
    try:
        yield reads
    finally:
        state.fallback_reads = saved


def check_trait_query(what: str) -> None:
    """Test mode (callers test FACT_CHECKS): a trait or conformance query
    (`what`) runs only once the records it can reach are solved -- never
    inside a trait window, except inside a provider's solve. Raised whatever
    the queried type is, so an early reader is caught even when the type it
    happens to ask about is already published."""
    if records_unsolved():
        state = current_state()
        assert state is not None
        raise FactNotFinal(
            f"{what} queried inside the trait window of '{state.windows[-1]}' "
            f"(before its 'types' seal); read at {_caller_site()}")


# -- auditing ----------------------------------------------------------------

@dataclass
class Publish:
    fact: Fact[Any]
    subject: Any
    value: Any
    where: str


@dataclass
class FactLog:
    """What `--explain-fact` / `--dump-facts` read: every publish and every
    seal event, in order. Recorded only when a compile asks for it."""
    publishes: list[Publish] = field(default_factory=list)
    seals: list[str] = field(default_factory=list)
    # Each module's semantic context by module name, kept from its creation
    # so a cause chain renders even when the module's declarations stopped
    # at an error (before the compiler keeps its analyzer).
    contexts: dict[str, Any] = field(default_factory=dict)


def seal_instance(seal: Seal, module_name: str, display_name: str) -> str:
    """`types[main]`: a seal of one module, the entry module by its file."""
    return f"{seal.label}[{display_name if module_name == '__main__' else module_name}]"


def note_seal(name: str) -> None:
    state = current_state()
    log = state.log if state is not None else None
    if log is not None:
        log.seals.append(name)
