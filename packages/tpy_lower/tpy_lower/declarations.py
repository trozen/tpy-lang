"""The declarations: every function and class the compiler knows, as THIR says
them. Bodies, globals and modules are for whoever lowers the program."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, replace
from typing import TypeAlias

from tpy_thir import (
    Argument, Borrowed, BuiltinDecl, Change, ClassDecl, ClassId, ClassType, Effects, Element,
    FieldDecl, FixedInt, FuncId, FunctionDecl, FunctionKind, GlobalDecl, NativeClass,
    NativeFunction, ParamDecl, Path, ProtocolDecl, Ref, Type, TypeParam, TypeVar, Unit,
)

from . import sema
from .errors import MissingFact, NotSupported, Unlowered, UsesNotSupported

Id: TypeAlias = FuncId | ClassId
Decl: TypeAlias = FunctionDecl | ClassDecl | ProtocolDecl


@dataclass(frozen=True)
class Declarations:
    """`left_out`: why a declaration has no THIR. One that needs another that
    was left out is left out too, so what is here is complete.

    `variables`: those of the classes. Of a class with one that has no THIR no body can
    have objects.

    In source order: functions, then the methods of one class after another,
    then the constructors that no class declares."""
    functions: tuple[FunctionDecl, ...]
    classes: tuple[ClassDecl, ...]
    protocols: tuple[ProtocolDecl, ...]
    builtins: tuple[BuiltinDecl, ...]
    left_out: Mapping[Id, Unlowered]
    variables: tuple[GlobalDecl, ...] = ()


def declarations(modules: sema.Modules) -> Declarations:
    """What the compiler registered for these modules, without bodies."""
    modules = list(modules)
    found: dict[Id, Decl] = {}
    builtins: list[BuiltinDecl] = []
    left_out: dict[Id, Unlowered] = {}
    variables: list[GlobalDecl] = []
    known = sema.all_classes(modules)
    functions = func_ids(modules)
    named: dict[FuncId, list[tuple[sema.Func, FuncId]]] = defaultdict(list)
    for f, fid in functions:
        named[replace(fid, overload=0)].append((f, fid))
    # Of a function that checks its index, and the one that does the same unchecked.
    twins: list[tuple[FuncId, FuncId]] = []
    for f, fid in functions:
        try:
            twin = sema.unchecked(f)
            if twin is not None:
                name = replace(fid, name=sema.name(twin), overload=0)
                unchecked = next((i for g, i in named[name] if sema.is_same(g, twin)), None)
                if unchecked is None:
                    raise MissingFact(None, f"declaration of {_shown(name)}", "registration")
                twins.append((fid, unchecked))
            found[fid] = _function(f, fid)
        except Unlowered as e:
            left_out[fid] = e
    for c in known:
        cid = sema.class_id(c)
        try:
            cls = _protocol(c) if sema.is_protocol(c) else _class(c)
        except Unlowered as e:
            left_out[cid] = e
            continue
        if isinstance(cls, BuiltinDecl):
            builtins.append(cls)  # it names no other, and every program has it
            continue
        found[cid] = cls
        if isinstance(cls, ProtocolDecl):
            continue
        if sema.has_fields(c):
            try:
                variables += sema.class_variables(c)
            except NotSupported:
                pass  # Whoever needs the class is told.
        made = _default_constructor(cls)
        try:
            if _needs_constructor(c):
                found[made.id] = made
        except Unlowered as e:
            left_out[made.id] = e
    for checked, unchecked in twins:
        # The unchecked one is declared for its C++ alone, and says less.
        d, same = found.get(checked), found.get(unchecked)
        if isinstance(d, FunctionDecl) and d.native is not None \
                and isinstance(same, FunctionDecl) and same.native is not None:
            found[same.id] = replace(same, body=replace(same.native, effects=d.native.effects))
    left_out.update((id, NotSupported(None, "an enum")) for id in sema.all_enums(modules))
    _leave_out_users(found, left_out)
    return Declarations(tuple(d for d in found.values() if isinstance(d, FunctionDecl)),
                        tuple(d for d in found.values() if isinstance(d, ClassDecl)),
                        tuple(d for d in found.values() if isinstance(d, ProtocolDecl)),
                        tuple(builtins), left_out, tuple(variables))


def func_ids(modules: sema.Modules) -> list[tuple[sema.Func, FuncId]]:
    """Every function, in source order. Those of one name are numbered as they
    come, before any is left out: what THIR can say yet must not change a
    number."""
    modules = list(modules)
    count: Counter[FuncId] = Counter()
    out = []
    for f in [*sema.all_functions(modules),
              *(m for c in sema.all_classes(modules) for m in sema.methods(c))]:
        owner = sema.class_id(f.owner) if f.owner is not None else None
        first = FuncId(owner.module if owner is not None else sema.module(f),
                       owner.name if owner is not None else None, sema.name(f))
        out.append((f, replace(first, overload=count[first])))
        count[first] += 1
    return out


def source_lines(modules: sema.Modules) -> dict[tuple[Id, str | None], int | None]:
    """Where every function and class stands in its file, and under (class, name) each field
    and variable of a class."""
    modules = list(modules)
    found: dict[tuple[Id, str | None], int | None] = {
        (id, None): sema.line(f) for f, id in func_ids(modules)}
    for m in modules:
        for c, at in sema.classes_of(m):
            id = sema.class_id(c)
            found[id, None] = at
            found.update(((id, name), line) for name, line in sema.field_lines(c))
    return found


def _leave_out_users(found: dict[Id, Decl], left_out: dict[Id, Unlowered]) -> None:
    users: dict[Id, list[Id]] = defaultdict(list)
    protocols = {d.id: d for d in found.values() if isinstance(d, ProtocolDecl)}
    steps: dict[ClassId, list[Id]] = defaultdict(list)
    for id in (*found, *left_out):
        if isinstance(id, FuncId) and id.owner is not None \
                and id.name in ("__iter__", "__next__"):
            steps[ClassId(id.module, id.owner)].append(id)
    for id, d in found.items():
        needed = list(uses(d))
        if isinstance(d, FunctionDecl):
            if d.id.owner is not None:
                owner = ClassId(d.id.module, d.id.owner)
                # A built-in type is no class here.
                needed += [owner] if owner in found or owner in left_out else []
            # Whether a bound hands elements out is asked of these.
            for p in _with_above(d.type_params, protocols):
                needed += steps[p]
        for used in needed:
            if used not in found and used not in left_out:
                left_out[used] = MissingFact(None, f"declaration of {_shown(used)}", "registration")
            users[used].append(id)
    gone = list(left_out)
    while gone:
        used = gone.pop()
        for id in users[used]:
            if found.pop(id, None) is not None:
                left_out[id] = UsesNotSupported(None, f"a use of {_shown(used)}")
                gone.append(id)


def _with_above(params: Iterable[TypeParam],
                protocols: Mapping[ClassId, ProtocolDecl]) -> set[ClassId]:
    """The protocols that are bounds, and those they extend."""
    out: set[ClassId] = set()
    todo = [p.bound for p in params if isinstance(p.bound, ClassType)]
    while todo:
        p = protocols.get(todo.pop().id)
        if p is not None and p.id not in out:
            out.add(p.id)
            todo += p.extends
    return out


def _shown(id: Id) -> str:
    return ".".join(filter(None, (id.module, getattr(id, "owner", None), id.name)))


def uses(d: Decl) -> Iterator[ClassId]:
    """The classes and protocols that a declaration names."""
    types = [p.bound for p in d.type_params if p.bound is not None]
    if isinstance(d, ClassDecl):
        types += [f.type for f in d.known_fields]
    elif isinstance(d, ProtocolDecl):
        types += d.extends
    else:
        types += [*(p.type for p in d.params), d.result]
    for t in types:
        yield from _classes_in(t)


def _classes_in(t: Type) -> Iterator[ClassId]:
    if isinstance(t, (Ref, Borrowed)):
        yield from _classes_in(t.target)
    elif isinstance(t, ClassType):
        yield t.id
        for a in t.args:
            if isinstance(a, Type):
                yield from _classes_in(a)


# ------------------------------------------------------------------ functions

def _function(f: sema.Func, id: FuncId) -> FunctionDecl:
    sema.refuse_form(f)
    if f.owner is not None:
        sema.refuse_kind(f.owner)
    receiver = sema.receiver(f)
    kind = (FunctionKind.FUNCTION if receiver == "none" else
            FunctionKind.INIT if id.name == "__init__" else FunctionKind.METHOD)
    params = [] if kind is FunctionKind.FUNCTION else [
        ParamDecl("self", _self_type(f, kind, receiver), receiver == "owned")]
    type_params = list(sema.type_params(f))
    writable = {0} if _may_write_self(f, receiver) else set()
    for name, slot in sema.params(f):
        t = slot.type
        if t is None:
            # A parameter declared with a protocol takes any type that has it.
            hidden = _unused("I", (p.name for p in type_params))
            type_params.append(TypeParam(hidden, bound=slot.protocol))
            t = TypeVar(hidden)
            # Only a list can be lent to who wants its elements, or given away.
            if slot.readonly or not (slot.elements or slot.owned):
                t = Borrowed(t, slot.readonly)
        # A function that promises nothing may change all it can reach, so only
        # what it is called on is worth a name.
        if sema.promises(f) and not slot.owned and not slot.readonly and (
                slot.protocol is not None or isinstance(t, (Ref, Borrowed))):
            writable.add(len(params))
        params.append(ParamDecl(name, t, slot.owned))
    result = sema.result(f) if kind is not FunctionKind.INIT else Unit()
    native = None
    if sema.is_native(f):
        binding = sema.binding(f)
        has_self = kind is not FunctionKind.FUNCTION
        native = NativeFunction(_effects(f, params, writable),
                                {"cpp": binding} if binding is not None else {},
                                frozenset(k + has_self for k in sema.adopts(f)))
    return FunctionDecl(id, tuple(params), result, native, kind, tuple(type_params),
                        noalloc=sema.is_noalloc(f), may_interrupt=sema.may_interrupt(f))


def _unused(name: str, taken: Iterable[str]) -> str:
    taken = set(taken)
    n, found = 1, name
    while found in taken:
        n += 1
        found = f"{name}{n}"
    return found


def _self_type(f: sema.Func, kind: FunctionKind, receiver: str) -> Type:
    assert f.owner is not None
    t = sema.self_type(f.owner)
    if kind is FunctionKind.INIT:
        return Ref(t, receiver == "readonly")
    if isinstance(t, TypeVar):
        # Behind a protocol there may be a value, which is no reference unless
        # the method changes it.
        return Borrowed(t, True) if receiver == "readonly" else Ref(t)
    if receiver == "owned" or not isinstance(t, ClassType):
        return t
    if receiver == "readonly" and sema.is_value(f.owner):
        return t
    return Ref(t, receiver == "readonly")


def _may_write_self(f: sema.Func, receiver: str) -> bool:
    return receiver == "borrowed" and f.owner is not None and isinstance(
        sema.self_type(f.owner), ClassType)


def _effects(f: sema.Func, params: list[ParamDecl], writable: set[int]) -> Effects:
    has_self = sema.receiver(f) != "none"
    # The one element that an index names, where nothing else is touched. What
    # a key names may not be there yet, and to remove one moves the others.
    at = (Path(0, (Element(Argument(1)),))
          if sema.is_element_access(f) and isinstance(params[1].type, FixedInt)
          and (sema.is_pure(f) or sema.moves_none(f)) else None)
    reads = {Path(i) for i in range(len(params))}
    if at is not None:
        reads = reads - {Path(0)} | {at}
    writes = set() if sema.is_pure(f) else {
        (at, Change.REPLACES) if at is not None and i == 0 else (Path(i), Change.RESIZES)
        for i in writable}
    # An access that only reads is given an index alone, which nothing keeps.
    stored = sema.stores_its_arguments(f) or at is not None
    keeps = {(at or Path(0, (Element(),)), Path(i)) for i in range(1, len(params))
             if stored and not isinstance(params[i].type, FixedInt)}
    # An index is a value, so what an access gives is from `self`.
    refers = frozenset(
        at if at is not None else
        Path(i + has_self, (Element(),) if i in sema.result_from_elements(f) else ())
        for i in sema.result_from(f))
    return Effects(sema.promises(f), frozenset(reads), frozenset(writes), frozenset(keeps),
                   refers)


# -------------------------------------------------------------------- classes

def _protocol(c: sema.Cls) -> ProtocolDecl:
    sema.refuse_kind(c)
    return ProtocolDecl(sema.class_id(c), sema.type_params(c), sema.extends(c))


def _class(c: sema.Cls) -> ClassDecl | BuiltinDecl:
    sema.refuse_kind(c)
    t = sema.self_type(c)
    binding = sema.class_binding(c)
    bindings = {"cpp": binding} if binding is not None else {}
    if not isinstance(t, ClassType):
        return BuiltinDecl(sema.class_id(c), t, bindings)
    fields: tuple[FieldDecl, ...] | NativeClass
    if sema.has_fields(c):
        fields = tuple(sema.fields(c))
    else:
        fields = NativeClass(bindings, sema.carries_ref(c), sema.is_fixed_array(c), sema.like(c))
    return ClassDecl(t.id, sema.type_params(c), fields, sema.is_value(c), sema.copyable(c),
                     sema.home(c))


def _needs_constructor(c: sema.Cls) -> bool:
    """Whether the class has one without declaring it."""
    return (sema.has_fields(c) and all(sema.name(m) != "__init__" for m in sema.methods(c))
            and sema.is_default_constructible(c))


def _default_constructor(cls: ClassDecl) -> FunctionDecl:
    t = ClassType(cls.id, tuple(TypeVar(p.name) for p in cls.type_params))
    return FunctionDecl(FuncId(cls.id.module, cls.id.name, "__init__"),
                        (ParamDecl("self", Ref(t)),), Unit(), None, FunctionKind.INIT,
                        cls.type_params, may_interrupt=True)
