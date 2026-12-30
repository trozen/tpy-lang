"""What a module-level name means: one object per module, `OuterNames`,
answers with the target a name denotes, from the module's own bindings and
explicit imports, then the star that brings it, then the builtins."""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field, replace
from enum import Enum
from typing import TYPE_CHECKING, Callable, Container, Iterable, Mapping, Protocol

if TYPE_CHECKING:
    from .module_run import ModuleRun
    from .parse.nodes import ImportRecord, SourceLocation
    from .run_bindings import ModuleBindings, RunBinding

Pair = tuple[str, str]


class Layer(Enum):
    OWN = "own"
    IMPORT = "import"
    STAR = "star"
    BUILTIN = "builtin"


class OwnKind(Enum):
    """What the module's own statements (or an expansion) make a name; the
    value is the word a message uses."""
    CLASS = "class"
    ALIAS = "type alias"
    FUNCTION = "function"
    VARIABLE = "variable"
    # A bare annotation (`x: T`): CPython binds nothing there, so every
    # other layer answers first.
    DECLARED = "declaration"

    @property
    def names_type(self) -> bool:
        return self in (OwnKind.CLASS, OwnKind.ALIAS)


class TargetState(Enum):
    # As the import spells it; not looked up yet, or no class.
    RAW = "raw"
    # The defining module and name of a class, enum or protocol.
    TYPE = "type"
    # A `type` alias of its defining module.
    ALIAS = "type alias"
    FUNCTION = "function"
    VARIABLE = "variable"

    @property
    def names_type(self) -> bool:
        return self in (TargetState.TYPE, TargetState.ALIAS)

    @property
    def names_value(self) -> bool:
        return self in (TargetState.FUNCTION, TargetState.VARIABLE)


@dataclass(frozen=True)
class Target:
    """What an import or a star binds a name to: attribute `name` of
    `module`, or module `module` itself (`name` None). `module` is the public
    name a private stub of the compiler's own package declares (`tpy` for
    `tpy._core._types`), any other module's own name, `held_by`
    the module an import statement takes the name from. `gives_way`: sema
    reads the importing module's own binding of the name instead."""
    module: str
    name: str | None
    state: TargetState = TargetState.RAW
    held_by: str | None = None
    gives_way: bool = field(default=False, compare=False)

    @property
    def pair(self) -> Pair | None:
        return (self.module, self.name) if self.name is not None else None

    @property
    def holder(self) -> str:
        """The module whose attribute the name is."""
        return self.held_by or self.module

    def same(self, other: 'Target') -> bool:
        return (self.module, self.name) == (other.module, other.name)


@dataclass(frozen=True)
class OuterName:
    """The chain's answer for a name: `kind` says what the module itself
    makes it (OWN), `target` what it is taken from (the others), `star` the
    star statement that brings it, `row` the statement's binding of the
    name, once the module is parsed."""
    layer: Layer
    target: Target | None = None
    kind: OwnKind | None = None
    star: 'ImportRecord | None' = None
    row: 'RunBinding | None' = field(default=None, compare=False)

    @property
    def pair(self) -> Pair | None:
        return self.target.pair if self.target is not None else None


class Settled(Protocol):
    """A call that takes its form or origin from a complete chain."""
    def settle(self, chain: 'OuterNames') -> None: ...


@dataclass(frozen=True)
class ParseRead:
    """A name read while run statement `index` was parsed, asked again of the
    statements above it. `forms`: the answer, which of them the name means,
    chose a node's form. None: a type position reads the name, which means
    what the complete chain says. `in_body`: a function body reads it, once
    the module's names are complete. `within`: whether the brackets of a call
    that hold it, read as types, are types. `module`: the module the name was
    taken for, to read one of `forms` off it."""
    name: str
    index: int
    loc: 'SourceLocation | None'
    forms: Container[Pair] | None = None
    answer: Pair | None = None
    in_body: bool = False
    within: Callable[[], bool] | None = None
    module: str | None = None

    def answer_of(self, pair: Pair | None) -> Pair | None:
        return pair if self.forms is not None and pair in self.forms else None


@dataclass(frozen=True)
class UnionRead:
    """`X = A | B`, parsed as a type alias or as a value by what its named
    `arms` meant."""
    arms: tuple[ParseRead, ...]
    is_alias: bool


class OuterNames:
    def __init__(self, builtins: Callable[[], Mapping[str, Target]]) -> None:
        # The module's own names as the parser's scan of the tree finds
        # them, until the parsed statements' `bindings` replace it.
        self.scanned: dict[str, OwnKind] = {}
        self.bindings: 'ModuleBindings | None' = None
        # The bindings importing the module leaves, once its bodies are
        # analyzed.
        self.reached: 'Callable[[], ModuleBindings] | None' = None
        # The names the module's own stubs (`@builtin_type`, ...) declare,
        # with what each stands for once its statement is parsed: inside the
        # module the name means that.
        self.stubs: dict[str, Target | None] = {}
        # Whether a bare annotation declares what the C++ side provides.
        self.native = False
        # `type` aliases bound at the statement being parsed; all of the
        # module's once it is parsed.
        self.live_aliases: set[str] = set()
        # What no statement of the module spells: names a builder or macro
        # emitted, and a frontend's functions and variables.
        self.emitted: dict[str, OwnKind] = {}
        self.imports: dict[str, Target] = {}
        # The module's names over the run of the program's imports, once that
        # entered it: a submodule of it is bound there.
        self.run: 'ModuleRun | None' = None
        # The star import statements (`ImportRecord.star_names`), in order.
        self.stars: 'list[ImportRecord]' = []
        self._builtins = builtins
        self.parse_reads: list[ParseRead | UnionRead] = []
        # Calls by a bare or subscripted name, settled once the stars are
        # known.
        self.open_calls: list[Settled] = []

    def stub(self, name: str, qname: str | None = None) -> None:
        if qname is not None:
            self.stubs[name] = Target(*qname.rsplit(".", 1))
        else:
            self.stubs.setdefault(name)

    # -- the module's own names ------------------------------------------------

    def own_kind(self, name: str) -> OwnKind | None:
        """What the module's own statements make `name`, a stub included."""
        kind = (self.scanned.get(name) if self.bindings is None
                else self.bindings.held_kind(name))
        return OwnKind.VARIABLE if kind is OwnKind.DECLARED and self.native else kind

    def names_own_type(self, name: str) -> bool:
        kind = self.own_kind(name)
        return kind is not None and kind.names_type

    def hides_import(self, name: str) -> bool:
        """Whether a definition of the module takes `name` from a bare
        `import name`."""
        kind = self.own_kind(name)
        if kind is OwnKind.ALIAS and self.bindings is None:
            return name in self.live_aliases
        return kind not in (None, OwnKind.DECLARED) and name not in self.stubs

    # -- the chain -------------------------------------------------------------

    def lookup(self, name: str, above: int | None = None) -> OuterName | None:
        """What a read of `name` in the module means; with `above`, what the
        run statements before that one give it. A name no statement spells
        (a frontend's import) is bound before them all."""
        return self._submodule(name, above) or self.stated(name, above)

    def _submodule(self, name: str, above: int | None = None) -> OuterName | None:
        if self.run is None:
            return None
        module = self.run.submodule(name, self.run.steps[above] if above is not None else None)
        return OuterName(Layer.IMPORT, Target(module, None)) if module is not None else None

    def stated(self, name: str, above: int | None = None) -> OuterName | None:
        """`lookup`, of what the module's statements bind: its submodules
        aside."""
        own, imported, stars = self.hides_import(name), self.imports.get(name), self.stars
        rows = self.bindings.of(name) if self.bindings is not None else []
        last = next((b for b in reversed(rows) if b.name == name
                     and (above is None or b.index < above)), None)
        if above is not None and self.bindings is not None:
            stars = [s for s in stars
                     if any(b.stmt.node is s and b.index < above for b in rows)]
            if last is not None:
                own = own and last.target is None
            elif any(b.name == name for b in rows):
                own, imported = False, None
        if own:
            if above is None and self.bindings is not None:
                last = self.bindings.held_binding(name)
            return OuterName(Layer.OWN, kind=self.own_kind(name), row=last)
        found = self._under_own(name, imported, stars)
        if found is None or not rows:
            return found
        if found.star is not None:
            return replace(found, row=next(
                (b for b in rows if b.stmt.node is found.star), None))
        return replace(found, row=last) if found.layer is Layer.IMPORT else found

    def pair(self, name: str) -> Pair | None:
        """What an import, a star or the builtins make `name`."""
        found = self.lookup(name)
        return found.pair if found is not None else None

    def _under_own(self, name: str, imported: Target | None,
                   stars: 'list[ImportRecord]') -> OuterName | None:
        if (found := self._imported(name, imported, stars)) is not None:
            return found
        if (target := self._builtins().get(name)) is not None:
            return OuterName(Layer.BUILTIN, target)
        if name in self.stubs:
            stub = self.stubs[name]
            return OuterName(Layer.BUILTIN, stub) if stub is not None else None
        kind = self.emitted.get(name)
        if kind is None and self.own_kind(name) is OwnKind.DECLARED:
            kind = OwnKind.DECLARED
        return OuterName(Layer.OWN, kind=kind) if kind is not None else None

    @staticmethod
    def _imported(name: str, imported: Target | None,
                  stars: 'list[ImportRecord]') -> OuterName | None:
        if imported is not None:
            return OuterName(Layer.IMPORT, imported)
        found: OuterName | None = None
        for star in stars:
            target = star.star_names.get(name)
            # A star bringing the object the name already is binds nothing new.
            if target is not None and (found is None or not found.target.same(target)):
                found = OuterName(Layer.STAR, target, star=star)
        return found

    def muted(self, name: str) -> 'list[ImportRecord]':
        """The stars bringing `name` that another binding of it hides."""
        found = self.stated(name)
        return [s for s in self.stars if name in s.star_names
                and (found is None or s is not found.star)]

    def read(self, name: str) -> OuterName | None:
        """`lookup`, for sema, which reads a variable of the module where it
        is bound (never, in `if False: name = 1`) and the import or star above
        that."""
        return self._submodule(name) or self.read_stated(name)

    def read_stated(self, name: str) -> OuterName | None:
        """`read`, of what the module's statements bind."""
        found = self.stated(name)
        if (found is not None and found.layer is Layer.OWN
                and self.bindings is not None and not self.bindings.defines(name)):
            above = self._imported(name, self.imports.get(name), self.stars)
            if above is not None and not above.target.gives_way:
                return above
        return found

    def called(self, name: str) -> OuterName | None:
        """`read`, for the origin of a call: the variable where a statement
        that always runs assigns it below the import."""
        found = self.read(name)
        if (found is not None and found.layer in (Layer.IMPORT, Layer.STAR)
                and self.bindings is not None and self.bindings.reassigns(name, found.star)):
            return self.lookup(name)
        return found

    def modules(self) -> dict[str, str]:
        """Each name of the module that is a module, with that module."""
        names = self.imports.keys() | {n for s in self.stars for n in s.star_names}
        if self.run is not None:
            names |= self.run.submodules()
        return {name: f.target.module for name in names
                if (f := self.read(name)) is not None
                and f.target is not None and f.target.name is None}

    # -- outward ---------------------------------------------------------------

    def attribute(self, name: str) -> OuterName | None:
        """What `name` is for a module importing it from this one: this
        module's own name (OWN), or what it imports. An import that found the
        submodule of that name takes the module itself."""
        own = self._outward_kind(name)
        if own is not None and own is not OwnKind.DECLARED:
            return OuterName(Layer.OWN, kind=own)
        found = self._imported(name, self.imports.get(name), self.stars)
        if found is None and own is not None:
            return OuterName(Layer.OWN, kind=own)
        return found

    def attribute_sources(self, name: str) -> list[OuterName]:
        """What may give module attribute `name`, the one that does last:
        `attribute`, with the stars a later one outranks."""
        found = self.attribute(name)
        if found is None or found.star is None:
            return [found] if found is not None else []
        return [OuterName(Layer.STAR, s.star_names[name], star=s)
                for s in self.stars if name in s.star_names]

    def _outward_kind(self, name: str) -> OwnKind | None:
        if (kind := self.emitted.get(name)) is not None:
            return kind
        if self.reached is not None:
            return self.reached().held_kind(name)
        return self.own_kind(name)

    def own_names(self) -> set[str]:
        """The names the module's statements or an expansion bind, stars
        aside."""
        table = self.reached() if self.reached is not None else self.bindings
        own: Iterable[str] = table.held_names() if table is not None else self.scanned
        return set(self.emitted).union(own, self.imports)

    def attribute_names(self) -> set[str]:
        """Every name `attribute` answers."""
        return self.own_names().union(*(s.star_names for s in self.stars))

    def binds_variable(self, name: str) -> bool:
        """Whether a statement of the module makes `name` a variable."""
        return (self.emitted.get(name) or self.own_kind(name)) in (
            OwnKind.VARIABLE, OwnKind.DECLARED)


class ParseView:
    """The parser's access to the chain. `ask` is the only read that may
    choose a node's form: it logs the question, asked again once the chain
    is complete."""

    def __init__(self, chain: OuterNames) -> None:
        self.chain = chain
        # The run statement being parsed; None outside the walk of a module's
        # statements.
        self.at: int | None = None
        # A function body runs later, when the module's names are complete.
        self.in_body = False
        # `ParseRead.within` of the names being read.
        self.within: Callable[[], bool] | None = None
        # In the brackets of a call, read as type arguments: they may be an
        # index, and CPython runs no function with type arguments. A class's
        # are read again as its type.
        self.unordered = False

    def _asked(self, name: str, forms: Container[Pair],
               loc: 'SourceLocation | None') -> ParseRead:
        pair = self.chain.pair(name)
        return ParseRead(name, self.at, loc, forms, pair if pair in forms else None,
                         self.in_body, self.within)

    def ask(self, name: str, forms: Container[Pair],
            loc: 'SourceLocation | None' = None) -> Pair | None:
        """Which of `forms` the name means here, if one."""
        read = self._asked(name, forms, loc)
        if self.at is not None:
            self.chain.parse_reads.append(read)
        return read.answer

    def note_form(self, name: str, pair: Pair, loc: 'SourceLocation | None') -> None:
        """Log that the parser took `name` for `pair`."""
        if self.at is not None:
            self.chain.parse_reads.append(
                ParseRead(name, self.at, loc, (pair,), pair, self.in_body))

    def note_module(self, name: str, module: str, loc: 'SourceLocation | None') -> None:
        """Log that the parser read a form off `name`, taken for `module`."""
        if self.at is not None:
            self.chain.parse_reads.append(
                ParseRead(name, self.at, loc, (), in_body=self.in_body, module=module))

    def ask_union(self, arms: 'list[tuple[str, SourceLocation | None]]',
                  forms: Container[Pair], is_alias: bool) -> None:
        """Log that what `arms` mean here made a `|` statement an alias, or
        no alias."""
        if self.at is not None and arms:
            self.chain.parse_reads.append(UnionRead(
                tuple(self._asked(name, forms, loc) for name, loc in arms), is_alias))

    def note_type(self, name: str, loc: 'SourceLocation | None') -> None:
        """A type position at `loc` reads `name`."""
        if self.at is not None and not (self.in_body or self.unordered):
            self.chain.parse_reads.append(ParseRead(name, self.at, loc, within=self.within))

    def note_call(self, call: Settled) -> None:
        """Settle `call`: now outside a module's statements, else once the
        chain is complete."""
        if self.at is None:
            call.settle(self.chain)
        else:
            self.chain.open_calls.append(call)


def spread_star_names(
    stars: 'list[tuple[str, ImportRecord]]',
    names_of: Callable[[str], Iterable[str]],
    exportable: Callable[[str, str], bool],
) -> None:
    """Give each of `stars` ((module, statement) pairs) every name its source
    holds, the names other `stars` bring that source included, as raw
    targets; `names_of` a module in `stars` leaves its stars out."""
    readers: 'dict[str, list[tuple[str, ImportRecord]]]' = {}
    for module, star in stars:
        assert star.from_module is not None
        readers.setdefault(star.from_module, []).append((module, star))
    held = {m: set(names_of(m)) for m in
            {m for m, _ in stars} | readers.keys()}
    work = deque((source, name) for source in readers for name in sorted(held[source]))

    def bring(module: str, name: str) -> None:
        if name not in held[module]:
            held[module].add(name)
            if module in readers:
                work.append((module, name))

    for module, star in stars:
        for name in star.star_names:
            bring(module, name)
    while work:
        source, name = work.popleft()
        if not exportable(source, name):
            continue
        for module, star in readers[source]:
            if name not in star.star_names:
                star.star_names[name] = Target(source, name)
                bring(module, name)
