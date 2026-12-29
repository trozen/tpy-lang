"""What follows from the declarations of a program, decided here only: who
belongs to whom."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Iterator
from functools import cached_property

from ..model.decls import SELF, FunctionDecl, FunctionKind, ParamKind, Program
from ..model.nodes import Call, Global
from ..model.types import Borrowed, ClassId, ClassType, Ref, Type, TypeVar, target_of


class Index:
    """The declarations of a program by their ids, and what follows from them."""

    def __init__(self, program: Program) -> None:
        self.program = program
        self.functions = {f.id: f for f in program.functions}
        self.classes = {c.id: c for c in program.classes}
        self.protocols = {p.id: p for p in program.protocols}
        self.globals = {g.place: g.type for g in program.globals}
        self.finals = frozenset(g.place for g in program.globals if g.final)
        self.fields = {c.id: {f.name: f.type for f in c.known_fields}
                       for c in program.classes}
        members: dict[ClassId, list[FunctionDecl]] = {}
        for f in program.functions:
            if f.id.owner is not None:
                members.setdefault(ClassId(f.id.module, f.id.owner), []).append(f)
        self.members = {c: tuple(fs) for c, fs in members.items()}

    @cached_property
    def written(self) -> tuple[FunctionDecl, ...]:
        """The functions that an output makes from their statements: neither those it provides
        itself nor what a protocol asks for, which nobody calls."""
        return tuple(f for f in self.program.functions if f.native is None and (
            f.id.owner is None or ClassId(f.id.module, f.id.owner) not in self.protocols))

    @cached_property
    def class_vars(self) -> dict[ClassId, tuple[Global, ...]]:
        """The globals each class owns, in the order of their declarations."""
        out: dict[ClassId, list[Global]] = {c: [] for c in self.classes}
        for g in self.globals:
            if g.owner is not None:
                out.setdefault(ClassId(g.module, g.owner), []).append(g)
        return {c: tuple(gs) for c, gs in out.items()}

    @cached_property
    def builtins(self) -> dict[ClassId, Type]:
        """The type whose functions an owner holds that is not declared itself
        (`int`, `str`): what the first of them takes as `self`."""
        out: dict[ClassId, Type] = {}
        for c, fs in self.members.items():
            if c in self.classes or c in self.protocols:
                continue
            found = next((target_of(f.params[0].type) for f in fs
                          if f.kind is not FunctionKind.FUNCTION and f.params), None)
            if found is not None and not isinstance(found, ClassType):
                out[c] = found
        return out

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

    @cached_property
    def own_copy(self) -> frozenset[ClassId]:
        """The classes with a `__copy__`."""
        return frozenset(c for c, fs in self.members.items()
                         if any(f.id.name == "__copy__" for f in fs))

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
