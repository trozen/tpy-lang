"""What follows from the declarations of a program, decided here only: who
belongs to whom."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Iterator
from functools import cached_property

from ..model.decls import (
    SELF, ClassDecl, FunctionDecl, GlobalDecl, ParamKind, Path, Program,
)
from ..model.nodes import (
    Block, Call, Convert, FuncId, Global, Literal, Logic, Op, Read, Value, walk,
)
from ..model.types import Borrowed, ClassId, ClassType, Ref, Type, TypeVar
from .order import needed_first


class Index:
    """The declarations of a program by their ids, and what follows from them."""

    def __init__(self, program: Program) -> None:
        self.program = program
        self.functions = {f.id: f for f in program.functions}
        self.classes = {c.id: c for c in program.classes}
        self.protocols = {p.id: p for p in program.protocols}
        self.builtins = {b.id: b.type for b in program.builtins}
        self.globals = {g.place: g.type for g in program.globals}
        self.finals = frozenset(g.place for g in program.globals if g.final)
        self.started = frozenset(g.place for g in program.globals if g.value is not None)
        self.fields = {c.id: {f.name: f.type for f in c.known_fields}
                       for c in program.classes}
        members: dict[ClassId, list[FunctionDecl]] = {}
        for f in program.functions:
            if f.id.owner is not None:
                members.setdefault(ClassId(f.id.module, f.id.owner), []).append(f)
        self.members = {c: tuple(fs) for c, fs in members.items()}
        self._inside: dict[ClassId, tuple[ClassId, ...]] = {}
        self._run_at_end: dict[ClassId, tuple[FuncId, ...]] = {}
        self._looked_into: set[Type] = set()

    def is_constant(self, g: Global) -> bool:
        """Whether a variable has its one value before any code runs: a `Final` with a
        start value."""
        return g in self.finals and g in self.started

    @cached_property
    def written(self) -> tuple[FunctionDecl, ...]:
        """The functions that an output makes from their statements: neither those it provides
        itself nor what a protocol asks for, which nobody calls."""
        return tuple(f for f in self.program.functions if f.native is None and (
            f.id.owner is None or ClassId(f.id.module, f.id.owner) not in self.protocols))

    @cached_property
    def start_order(self) -> tuple[GlobalDecl, ...]:
        """The variables with a start value, each behind those that its own reads."""
        return tuple(g for group, _ in self._start_groups for g in group)

    @cached_property
    def start_circles(self) -> frozenset[Global]:
        """The variables whose start value leads back to themselves, as only a wrong program has."""
        return frozenset(g.place for group, circle in self._start_groups if circle for g in group)

    @cached_property
    def _start_groups(self) -> list[tuple[tuple[GlobalDecl, ...], bool]]:
        by_place = {g.place: g for g in self.program.globals if g.value is not None}
        return [(tuple(by_place[p] for p in group), circle) for group, circle in needed_first({
            g.place: globals_in(g.value) for g in by_place.values() if g.value is not None})]

    @cached_property
    def class_vars(self) -> dict[ClassId, tuple[GlobalDecl, ...]]:
        """The variables of each class, each behind those that its start value reads."""
        out: dict[ClassId, list[GlobalDecl]] = {c: [] for c in self.classes}
        for g in (*self.start_order, *(g for g in self.program.globals if g.value is None)):
            if g.place.owner is not None:
                out.setdefault(ClassId(g.place.module, g.place.owner), []).append(g)
        return {c: tuple(gs) for c, gs in out.items()}

    @cached_property
    def views(self) -> dict[Type, ClassDecl]:
        """For a type the class whose objects look at a value of it, `StrView` for `str`."""
        return {c.native.view_of: c for c in self.program.classes
                if c.native is not None and c.native.view_of is not None}

    def own_type(self, c: ClassId) -> Type | None:
        """The `self` of the functions of the class or protocol, by its own type
        parameters."""
        if c in self.protocols:
            return SELF
        decl = self.classes.get(c)
        if decl is None:
            return self.builtins.get(c)
        return ClassType(c, tuple(TypeVar(p.name) for p in decl.type_params))

    @cached_property
    def _owner_of(self) -> dict[Type, ClassId]:
        return {t: c for c, t in self.builtins.items()}

    def methods(self, t: Type, name: str) -> list[FunctionDecl]:
        """The functions of this name in the class of `t`."""
        owner = t.id if isinstance(t, ClassType) else self._owner_of.get(t)
        return [f for f in self.members.get(owner, ()) if f.id.name == name] if owner else []

    def is_object(self, t: Type) -> bool:
        """Whether two variables could share one: a class that is no value type."""
        c = self.classes.get(t.id) if isinstance(t, ClassType) else None
        return isinstance(t, ClassType) and not (c is not None and c.value)

    def is_plain(self, c: ClassId) -> bool:
        """Whether it is a class of the program with one kind of objects, which variables share."""
        d = self.classes.get(c)
        return d is not None and d.native is None and not d.value and not d.type_params

    @cached_property
    def object_fields(self) -> dict[ClassId, tuple[tuple[str, ClassId], ...]]:
        """For each class of the program its fields with an object of another one in them, and that
        class. The object is a part of the one around it; what a container holds, or what a `Ref`
        refers to, is not."""
        program = {c.id for c in self.program.classes if c.native is None}
        return {c: tuple((f.name, f.type.id) for f in self.classes[c].known_fields
                         if isinstance(f.type, ClassType) and f.type.id in program)
                for c in self.classes if c in program}

    def inside(self, c: ClassId) -> tuple[ClassId, ...]:
        """The classes of all objects inside one of `c`, each once; `c` only if it contains
        itself."""
        if c not in self._inside:
            found: dict[ClassId, None] = {}
            todo = [c]
            while todo:
                for _, held in self.object_fields.get(todo.pop(), ()):
                    if held not in found:
                        found[held] = None
                        todo.append(held)
            self._inside[c] = tuple(found)
        return self._inside[c]

    @cached_property
    def inner_first(self) -> tuple[ClassId, ...]:
        """The classes of the program, each after those of the objects in it, else in the order of
        the program. Where a class contains itself no order is right."""
        return tuple(c for group, _ in self._inner_groups for c in group)

    @cached_property
    def in_itself(self) -> frozenset[ClassId]:
        """The classes that contain themselves."""
        return frozenset(c for group, circle in self._inner_groups if circle for c in group)

    @cached_property
    def _inner_groups(self) -> list[tuple[tuple[ClassId, ...], bool]]:
        return needed_first({c: [d for _, d in self.object_fields[c]] for c in self.object_fields})

    @cached_property
    def own_copy(self) -> frozenset[ClassId]:
        """The classes with a `__copy__`."""
        return frozenset(c for c, fs in self.members.items()
                         if any(f.id.name == "__copy__" for f in fs))

    @cached_property
    def enders(self) -> dict[ClassId, FuncId]:
        """What runs where an object of a class ends, its `__del__`, for the classes with one."""
        return {c: f.id for c, fs in self.members.items()
                for f in reversed(fs) if self.is_end(f.id)}

    def is_end(self, f: FuncId) -> bool:
        """Whether it is the `__del__` of a class."""
        return (f.name == "__del__" and f.owner is not None
                and ClassId(f.module, f.owner) in self.classes)

    def run_at_end(self, t: Type | None) -> tuple[FuncId, ...]:
        """What may run where an object of this type ends: also that of each object inside it."""
        if self.enders and t is not None and t not in self._looked_into:
            todo, seen = [t], {t}
            for held in todo:
                if isinstance(held, TypeVar) or isinstance(held, ClassType) and (
                        held.id not in self.classes or self.classes[held.id].type_params):
                    # A wrong "nothing" would let a value be moved that a `__del__` still reads.
                    raise TypeError(f"nothing says yet what runs where it ends: {held!r}")
                if isinstance(held, ClassType):
                    for f in self.classes[held.id].known_fields:
                        if f.type not in seen and f.type not in self._looked_into:
                            todo.append(f.type)
                            seen.add(f.type)
            self._looked_into |= seen
        return self.known_at_end(t)

    def known_at_end(self, t: Type | None) -> tuple[FuncId, ...]:
        """As `run_at_end`, without what a container or a class with type parameters holds."""
        if not isinstance(t, ClassType) or not self.enders:
            return ()
        if t.id not in self._run_at_end:
            self._run_at_end[t.id] = tuple(self.enders[c] for c in dict.fromkeys(
                (t.id, *self.inside(t.id))) if c in self.enders)
        return self._run_at_end[t.id]

    def copyable(self, t: Type | int) -> bool:
        """Whether a second one can be made, as the class says. Nothing speaks
        against a type parameter."""
        if not isinstance(t, ClassType):
            return True
        c = self.classes.get(t.id)
        if c is None:
            return t.id not in self.protocols  # behind one there may be any object
        return c.copyable is not None and all(
            self.copyable(a) for p, a in zip(c.type_params, t.args) if p.name in c.copyable)

    def element(self, t: Type | None) -> Type | None:
        """What a container holds, where its type arguments leave no doubt."""
        if not isinstance(t, ClassType):
            return None
        c = self.classes.get(t.id) or self.protocols.get(t.id)
        numbers = {p.name for p in c.type_params if p.kind is ParamKind.NUMBER} if c else set()
        names = [p.name for p in c.type_params] if c else [""] * len(t.args)
        types = [a for n, a in zip(names, t.args) if isinstance(a, Type) and n not in numbers]
        return types[0] if len(types) == 1 else None

    def may_refer(self, t: Type | int) -> bool:
        """Whether a value of the type may refer to an object that it does not
        own. A type parameter may be given one that does."""
        found = self._through(t)
        return found is None or bool(found)

    def _through(self, t: Type | int) -> frozenset[str] | None:
        """The type parameters whose types decide whether a `t` refers to
        something; None: it may, whatever they are."""
        if isinstance(t, TypeVar):
            return frozenset({t.name})
        if isinstance(t, (Ref, Borrowed)):
            return None
        if not isinstance(t, ClassType):
            return frozenset()
        c = self.classes.get(t.id)
        inside = self._holds_through.get(t.id)
        if c is None or inside is None:
            return None
        return _all_of(self._through(a) for p, a in zip(c.type_params, t.args) if p.name in inside)

    @cached_property
    def _holds_through(self) -> dict[ClassId, frozenset[str] | None]:
        """`_through` for each class, by its own type parameters. A class may
        hold others of its own: they start as holding nothing, and one is looked
        at again when what it holds has changed."""
        found: dict[ClassId, frozenset[str] | None] = {c: frozenset() for c in self.classes}
        self.__dict__["_holds_through"] = found  # `_through` reads what is found so far
        holders: dict[ClassId, set[ClassId]] = defaultdict(set)
        for c, fields in self.fields.items():
            for t in fields.values():
                for held in _classes_in(t):
                    holders[held].add(c)
        todo = list(self.classes)
        while todo:
            decl = self.classes[todo.pop()]
            if decl.native is None:
                now = _all_of(map(self._through, self.fields[decl.id].values()))
            else:
                now = None if decl.native.carries_ref else frozenset(
                    p.name for p in decl.type_params if p.kind is not ParamKind.NUMBER)
            if now != found[decl.id]:
                found[decl.id] = now
                todo += holders[decl.id]
        return found


def expensive_to_copy(index: Index, t: Type) -> bool:
    """Whether `t` is a value type whose copy may allocate. Such a value is given and held by
    reference where nobody can see that, and copied where somebody could."""
    try:
        return t.expensive_to_copy
    except AttributeError:
        raise TypeError(f"nothing says yet whether it is expensive to copy: {t!r}") from None


def view_can_change(t: Type) -> bool:
    """Of a type that is expensive to copy, whether a variable that looks at the value of
    another one can look at yet another later."""
    try:
        return t.view_can_change
    except AttributeError:
        raise TypeError(f"nothing says yet whether a view of it can change: {t!r}") from None


def never_modified(t: Type) -> bool:
    """Whether no operation changes a value of the type."""
    try:
        return t.never_modified
    except AttributeError:
        raise TypeError(f"nothing says yet whether it can be modified: {t!r}") from None


def gives_new(index: Index, call: Call) -> bool:
    """Whether what a call gives is a value that nobody else has. Asked of a result whose type is
    expensive to copy, as `str`: an iterator may point into what the function was lent. What a
    function of the program gives is; the output of a native one may hand out what a variable
    holds, but for one that adopts, whose declaration promises that it does not."""
    native = index.functions[call.target.func].native
    return native is None or bool(native.adopts)


def is_start_value(index: Index, v: Value) -> bool:
    """Whether something can have `v` before any code runs: what is worked out of constants and
    variables that do. Nothing in it has an effect but that it may fail, so that it can be written
    at a declaration and at every call that leaves an argument out."""
    return all(isinstance(n, (Literal, Op, Convert, Logic, Global))
               or isinstance(n, Read) and isinstance(n.place, Global)
               or isinstance(n, Call) and _only_works_out(index, n) for n in walk(v))


def _only_works_out(index: Index, v: Call) -> bool:
    """Whether a call only gives a value made of its arguments."""
    fn = index.functions.get(v.target.func)
    if fn is None or fn.native is None:
        return False
    does = fn.native.effects
    return (does.known and not does.writes and not does.keeps and not does.output
            and all(isinstance(p, Path) and isinstance(p.root, int) for p in does.reads))


def globals_in(v: Value) -> tuple[Global, ...]:
    """The variables of modules and classes that `v` names."""
    return tuple(n for n in walk(v) if isinstance(n, Global))


def gives_constant(index: Index, v: Value) -> bool:
    """Whether `v` gives the value of a constant, whatever runs before."""
    while isinstance(v, Block):
        v = v.value
    return isinstance(v, Read) and isinstance(v.place, Global) and index.is_constant(v.place)


def _all_of(parts: Iterable[frozenset[str] | None]) -> frozenset[str] | None:
    out: frozenset[str] = frozenset()
    for p in parts:
        if p is None:
            return None
        out |= p
    return out


def _classes_in(t: Type | int) -> Iterator[ClassId]:
    if isinstance(t, ClassType):
        yield t.id
        for a in t.args:
            yield from _classes_in(a)
