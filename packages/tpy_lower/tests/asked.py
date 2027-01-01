"""What the compiler answers about a declaration and what THIR says about it,
in the same words. The compiler is asked about its own types and flags as they
are registered, never through the reader that is tested here. The kind of a type
parameter is held against what the compiler does in
`test_lower_type_params.py`, as it takes the same questions to find that out."""

from __future__ import annotations

from collections.abc import Mapping
from itertools import product
from typing import Any

from tpyc.modules.type_resolution import get_iterable_element_type, owning_element_slot
from tpyc.parse.nodes import visible_type_params
from tpyc.sema.type_ops import REFERENCE_TYPE_PROTOCOL
from tpyc.typesys import (
    BIGINT, BOOL, BYTES, CHAR, FLOAT, FLOAT32, INT8, INT16, INT32, INT64, STR, UINT8,
    UINT16, UINT32, UINT64, ConcreteFrameType, ElementEffect, FunctionInfo,
    NominalType, NoneType, OwnType, ProtocolInfo, ReadonlyType, RecordInfo, RefType, SelfType,
    TpyType, TypeParamKind, TypeParamRef, VoidType, is_binding, judged_of,
    requirement_declared_params,
    requirement_whole_readonly,
)

from tpy_lower.sema import Cls, Func
from tpy_thir import (
    SELF, Argument, BigInt, Binding, BindingKind, Bool, Borrowed, BuiltinDecl, Bytes, Char,
    ClassDecl, ClassId, ClassType, Element, FixedInt, Float, FunctionDecl, FunctionKind, Index,
    ParamKind, ProtocolDecl, Ref, Str, Type, TypeParam, TypeVar, Typing, Unit,
)

Facts = dict[str, object]
BY_ITS_CLASS = "the name of its class"
Differences = dict[str, tuple[object, object]]
OBJECT = ClassId("test", "an object that cannot be copied")
FRAME = ConcreteFrameType("Iterator", (INT32,), is_protocol=True)
BUILT_IN: Mapping[Type, TpyType] = {
    BigInt(): BIGINT, Bool(): BOOL, Char(): CHAR, Str(): STR, Bytes(): BYTES,
    Float(32): FLOAT32, Float(64): FLOAT,
    FixedInt(8): INT8, FixedInt(16): INT16, FixedInt(32): INT32, FixedInt(64): INT64,
    FixedInt(8, False): UINT8, FixedInt(16, False): UINT16, FixedInt(32, False): UINT32,
    FixedInt(64, False): UINT64,
}
LIKE = {"tpy.String": Str(), "tpy.StrView": Str(), "tpy.BytesView": Bytes(),
        "builtins.bytearray": Bytes()}
WHOLE = [t for shown, t in BUILT_IN.items() if isinstance(shown, FixedInt)]
NAMES = {t.qualified_name(): t for t in BUILT_IN.values() if isinstance(t, NominalType)}


def different(asked: Facts, told: Facts) -> Differences:
    """What they answer differently, or only one of them: (compiler, THIR)."""
    nothing = "no answer"
    return {k: (asked.get(k, nothing), told.get(k, nothing)) for k in {**asked, **told}
            if asked.get(k, nothing) != told.get(k, nothing)}


# ------------------------------------------------- what the compiler answers

class _Asked:
    def __init__(self, info: Any, owner: RecordInfo | ProtocolInfo | None, at: Any) -> None:
        self.info, self.owner, self.at = info, owner, at
        self.kinds: dict[str, TypeParamKind] = {}
        self.places = [] if owner is None else [owner]
        if isinstance(info, FunctionInfo):
            self.places.append(info)
        for i in self.places:
            self.kinds |= visible_type_params(i.body if isinstance(i, FunctionInfo) else i) or {}

    def start(self, f: Any) -> object:
        """The constant that a field is declared with."""
        judged = judged_of(f.default_expr)
        return judged and (judged.value, self.words(f.type, held=True))

    def kind(self, name: str) -> ParamKind:
        """The class decides about a `T` that its method declares again."""
        if self.kinds.get(name) is TypeParamKind.INT:
            return ParamKind.NUMBER
        for i in self.places:
            bound = i.type_param_bounds.get(name)
            if isinstance(bound, TypeParamRef):
                # A bound that is another one says nothing about a value.
                return (ParamKind.OBJECT if self.kind(bound.name) is ParamKind.OBJECT else
                        ParamKind.ANY)
            ref = TypeParamRef(name, bound)
            if ref.is_value_type():
                return ParamKind.VALUE
            if self.at.protocols.satisfies_bound(ref, REFERENCE_TYPE_PROTOCOL):
                return ParamKind.OBJECT
        return ParamKind.ANY

    def type_params(self) -> tuple[tuple[object, ...], ...]:
        """A bound that is asked for again is the one of the method."""
        found = {n: i.type_param_bounds.get(n) for i in self.places for n in i.type_params}
        for i in self.places:
            found |= i.type_param_bounds
        return tuple((n, self.kind(n), b and self.words(b, held=True)) for n, b in found.items())

    def is_value(self, t: TpyType) -> bool:
        if isinstance(t, TypeParamRef):
            return self.kind(t.name) in (ParamKind.VALUE, ParamKind.NUMBER)
        return t.is_value_type()

    def is_open(self, t: TpyType) -> bool:
        """The `T` of a protocol, which a reference may stand for."""
        return isinstance(t, TypeParamRef) and isinstance(self.owner, ProtocolInfo)

    def own_type(self, args: Mapping[str, TpyType | int] = {}) -> NominalType:
        assert self.owner is not None
        return NominalType(self.owner.name, tuple(
            args.get(n, TypeParamRef(n, self.owner.type_param_bounds.get(n), k)) for n, k in
            (visible_type_params(self.owner) or {}).items() if n in self.owner.type_params),
            is_protocol=isinstance(self.owner, ProtocolInfo),
            _module_qname=self.owner.qualified_name())

    def words(self, t: TpyType, lent: bool = False, held: bool = False) -> str:
        """`lent`: an object is somebody else's here, if nothing says that it is
        handed over. `held`: it is a part of what holds it."""
        readonly = own = False
        while isinstance(t, (RefType, ReadonlyType, OwnType)):
            lent |= isinstance(t, RefType)
            readonly |= isinstance(t, ReadonlyType)
            own |= isinstance(t, OwnType)
            t = t.wrapped
        itself = isinstance(t, SelfType) and self.owner is not None
        if itself and isinstance(self.owner, ProtocolInfo):
            return ("own " if own else _lent(readonly)) + SELF.name
        if itself:
            t = self.own_type()
        text = str(t)
        if isinstance(t, NominalType) and t.qualified_name() not in NAMES:
            text = t.qualified_name() + "".join(
                f"[{a if isinstance(a, int) else self.words(a, True, not t.is_protocol)}]"
                for a in t.type_args)
        if self.is_value(t) or _is_protocol(t) and not itself:
            return text
        if self.is_open(t):
            return ("own " if own else "") + ("readonly " if readonly else "") + text
        # What is readonly belongs to somebody else.
        if own or not (lent or readonly or held):
            return text if held else "own " + text
        return text if held and not readonly else _lent(readonly) + text

    def facts(self) -> Facts:
        i = self.info
        is_function = isinstance(i, FunctionInfo)
        if is_function:
            params = [(p.name, i.declared_param(k)) for k, p in enumerate(i.params)]
            whole = i.declared_readonly
        else:
            assert isinstance(self.owner, ProtocolInfo)
            params = list(zip((n for n, _ in i.params),
                              requirement_declared_params(i, self.owner)))
            whole = requirement_whole_readonly(i, self.owner)
        is_method = self.owner is not None and not (is_function and i.is_staticmethod)
        type_params = list(self.type_params())
        out: Facts = {
            "kind": FunctionKind.FUNCTION if not is_method else
            FunctionKind.INIT if i.name == "__init__" else FunctionKind.METHOD,
            "parameters": tuple(n for n, _ in params), "noalloc": is_function and i.is_noalloc}
        for k, (_, p) in enumerate(params):
            t, own = p.core, False
            while isinstance(t, (RefType, ReadonlyType, OwnType)):
                own |= isinstance(t, OwnType)
                t = t.wrapped
            wants = owning_element_slot(p.core, self.at.ctx.registry)
            out[f"{k} is taken over"] = own
            # What becomes of the elements is of interest for objects alone.
            out[f"{k} wants elements"] = wants and not self.hands_out_values(t)
            if _is_protocol(t):
                names = [n for n, *_ in type_params]
                made_up = next(n for n in ("I", *(f"I{x}" for x in range(2, 99)))
                               if n not in names)
                type_params.append((made_up, ParamKind.ANY, self.words(t)))
                itself = "" if isinstance(self.owner, ProtocolInfo) else "own "
                out[f"{k}"] = (itself if own or wants else _lent(p.readonly)) + made_up
                continue
            if self.is_open(t):
                readonly = p.readonly and not self.is_value(t)
                out[f"{k}"] = ("readonly " if readonly else "") + str(t)
                continue
            how = OwnType(t) if own else RefType(ReadonlyType(t) if p.readonly else t)
            out[f"{k}"] = self.words(how)
            record = self.at.ctx.registry.get_record_for_type(t) if t.is_value_type() else None
            if not own and record is not None and self.at.ctx.is_type_non_copyable(t):
                out[f"{k} is lent"] = "a value of which there is no second one"
        out["type parameters"] = tuple(type_params)
        t = i.return_type
        nothing = t is None or isinstance(t, (VoidType, NoneType))
        out["result"] = "nothing" if nothing else self.words(t, not is_function)
        if is_method:
            out["self"] = self.receiver(whole)
            out["self is taken over"] = is_function and i.is_consuming
        out["written in C++ as"] = self.binding(is_method)
        if out["written in C++ as"] is not None:
            out |= self.effects(params, is_method, nothing)
        return out

    def hands_out_values(self, t: TpyType) -> bool:
        step = get_iterable_element_type(t, self.at.ctx.registry)
        return self.is_value(step.wrapped if isinstance(step, OwnType) else step)

    def receiver(self, readonly: bool) -> str:
        if isinstance(self.owner, ProtocolInfo):
            return _lent(readonly) + SELF.name
        t = self.own_type()
        text = self.words(t, held=True)
        if isinstance(self.info, FunctionInfo) and self.info.is_consuming:
            return text if t.is_value_type() else "own " + text
        # A value is changed or made in its place, and read otherwise. A
        # built-in one is never changed.
        if t.is_value_type() and self.info.name != "__init__" and (
                readonly or t.qualified_name() in NAMES):
            return text
        return _lent(readonly) + text

    def binding(self, is_method: bool) -> Binding | str | None:
        i = self.info
        if not isinstance(i, FunctionInfo) or not is_binding(i):
            return None
        if i.cpp_template is not None:
            return Binding(BindingKind.TEMPLATE, i.cpp_template)
        if i.name == "__init__" and i.native_name is None:
            return BY_ITS_CLASS
        return Binding(BindingKind.METHOD if is_method and not i.native_function else
                       BindingKind.FUNCTION, i.native_name or i.name)

    def effects(self, params: list[Any], is_method: bool, nothing: bool) -> Facts:
        """Of an unchecked twin those of the function it is the twin of."""
        i, me = self.checked(), int(is_method)
        assert isinstance(i, FunctionInfo)
        known = i.is_transient or i.is_pure
        itself, any_of_it = "0", "0[any]"
        change = "resizes"
        if i.element_access and params[0][1].core in WHOLE and (i.is_pure or i.native_mutates):
            # The one element that its index names, and no other moves.
            itself = any_of_it = "0[argument 1]"
            change = "replaces"
        writes = set()
        if not i.is_pure:
            if is_method and not i.declared_readonly and not i.is_consuming \
                    and self.own_type().qualified_name() not in NAMES:
                writes.add((itself, change))
            for k, (_, p) in enumerate(params):
                t = p.core.wrapped if isinstance(p.core, RefType) else p.core
                # One that may change all it can reach names itself only.
                if known and not p.readonly and not isinstance(t, OwnType) \
                        and (_is_protocol(t) or not self.is_value(t)):
                    writes.add((str(k + me), "resizes"))
        # A `__setitem__` that does only that says it by `element_access` alone.
        stores = i.native_element_effect is ElementEffect.INSERT \
            or bool(i.element_access) and i.name == "__setitem__"
        keeps = {(any_of_it, str(k + me)) for k, (_, p) in enumerate(params)
                 if stores and p.core not in WHOLE}
        borrows = set() if nothing else {
            itself if k == -1 and itself != "0" else
            f"{k + me}[any]" if k in i.element_borrows_from else str(k + me)
            for k in i.return_borrows_from}
        return {"does nothing beside": known, "writes": writes, "keeps": keeps,
                "reads": {itself if k + me == 0 else str(k + me)
                          for k in range(-me, len(params))}, "result from": borrows,
                "may take over": {k + me for k in i.adopted_params}}

    def checked(self) -> Any:
        def spelled(f: Any) -> tuple[object, ...]:
            return f.name, f.declared_readonly, [str(p.type) for p in f.params]

        methods = self.owner.methods.values() if isinstance(self.owner, RecordInfo) else ()
        return next((f for fs in methods for f in fs if f.unchecked_twin is not None
                     and spelled(f.unchecked_twin) == spelled(self.info)), self.info)


def _is_protocol(t: TpyType) -> bool:
    return isinstance(t, NominalType) and t.is_protocol


def _lent(readonly: bool) -> str:
    return "lent readonly " if readonly else "lent "


def is_protocol(c: Cls) -> bool:
    return isinstance(c.info, ProtocolInfo)


# ------------------------------------------------------------ what THIR says

class _Said:
    def __init__(self, params: tuple[TypeParam, ...], owner: ClassId | None,
                 index: Index) -> None:
        self.index, self.params = index, params
        self.kinds = {p.name: p.kind for p in params}
        self.is_open = owner in index.protocols

    def words(self, t: Type, held: bool = False) -> str:
        own = "" if held else "own "
        if isinstance(t, (Ref, Borrowed)):
            own, t = _lent(t.readonly), t.target
            if not self.is_object(t):
                # No declaration lends what is no object, but for `self`.
                return own + self.words(t, True)
        if t in BUILT_IN:
            return str(BUILT_IN[t])
        if isinstance(t, TypeVar):
            return (own if self.is_object(t) else "") + t.name
        if not isinstance(t, ClassType):
            return str(t)
        text = f"{t.id.module}.{t.id.name}" + "".join(
            f"[{a if isinstance(a, int) else self.words(a, t.id not in self.index.protocols)}]"
            for a in t.args)
        return (own if self.is_object(t) else "") + text

    def is_object(self, t: Type) -> bool:
        if isinstance(t, TypeVar):
            return not self.is_open and self.kinds.get(t.name) not in (
                ParamKind.VALUE, ParamKind.NUMBER)
        return self.index.is_object(t) and not (
            isinstance(t, ClassType) and t.id in self.index.protocols)

    def type_params(self) -> tuple[tuple[object, ...], ...]:
        return tuple((p.name, p.kind, p.bound and self.words(p.bound, True))
                     for p in self.params)

    def facts(self, f: FunctionDecl) -> Facts:
        me, native = f.kind is not FunctionKind.FUNCTION, f.native
        out: Facts = {
            "kind": f.kind, "type parameters": self.type_params(),
            "parameters": tuple(p.name for p in f.params[me:]), "noalloc": f.noalloc,
            "result": "nothing" if f.result == Unit() else self.words(f.result),
            "written in C++ as": native.bindings.get("cpp", BY_ITS_CLASS)
            if native is not None else None}
        typing = Typing(self.index, f)
        for k, p in enumerate(f.params[me:]):
            out[f"{k} is taken over"] = p.owned
            out[f"{k} wants elements"] = typing.wants_elements(p)
            out[f"{k}"] = self.words(p.type)
        if me and f.params:
            of, t = f.params[0], f.params[0].type
            if of.name != "self" or of.owned and isinstance(t, (Ref, Borrowed)):
                out["self is declared as"] = of
            out["self"] = self.words(t)
            out["self is taken over"] = of.owned
        if native is not None:
            e = native.effects
            out |= {
                "does nothing beside": e.known, "reads": set(map(_part, e.reads)),
                "writes": {(_part(p), how.value) for p, how in e.writes},
                "keeps": {(_part(by), _part(p)) for by, p in e.keeps},
                "result from": set(map(_part, e.result_from)),
                "may take over": set(native.adopts)}
        return out


def _part(p: Any) -> str:
    def step(s: Any) -> str:
        if s == Element():
            return "[any]"
        by = s.index if isinstance(s, Element) else None
        return f"[argument {by.number}]" if isinstance(by, Argument) else f"[{s}]"

    return str(p.root) + "".join(map(step, p.steps))


def asked(f: Func) -> Facts:
    return _Asked(f.info, f.owner.info if f.owner is not None else None, f.at).facts()


def told(thir: FunctionDecl, index: Index) -> Facts:
    owner = ClassId(thir.id.module, thir.id.owner) if thir.id.owner else None
    return _Said(thir.type_params, owner, index).facts(thir)


# -------------------------------------------------------------------- classes

def protocol_facts(c: Cls, thir: ProtocolDecl, index: Index) -> tuple[Facts, Facts]:
    of, said = _Asked(None, c.info, c.at), _Said(thir.type_params, thir.id, index)
    assert isinstance(c.info, ProtocolInfo)
    return ({"type parameters": of.type_params(),
             "extends": tuple(of.words(t) for t in c.info.parent_protocols)},
            {"type parameters": said.type_params(), "extends": tuple(map(
                said.words, thir.extends))})


def class_facts(c: Cls, thir: ClassDecl, index: Index) -> tuple[Facts, Facts]:
    """What the compiler answers, and what THIR says."""
    info, at = c.info, c.at
    assert isinstance(info, RecordInfo)
    of = _Asked(None, info, at)
    said = _Said(thir.type_params, None, index)
    own = of.own_type()
    module = info.defining_module
    asked: Facts = {
        "type parameters": of.type_params(), "value": own.is_value_type(),
        "home": module if own.qualified_name() != f"{module}.{info.name}" else None,
        "fields": None if info.is_native else tuple(
            (f.name, of.words(f.type, held=True), of.start(f)) for f in info.emitted_fields())}
    told: Facts = {
        "type parameters": said.type_params(), "value": thir.value, "home": thir.home,
        "fields": None if thir.native is not None else tuple(
            (f.name, said.words(f.type, True),
             f.default and (f.default.value, said.words(f.default.type, True)))
            for f in thir.known_fields)}
    if info.is_native:
        asked |= {"view": info.is_borrowing_view, "like": LIKE.get(own.qualified_name()),
                  "fixed array": own.qualified_name() == "tpy.Array",
                  "written in C++ as": info.native_name and
                  Binding(BindingKind.TYPE, info.native_name)}
    n = thir.native
    if n is not None:
        told |= {"view": n.carries_ref, "like": n.like, "fixed array": n.fixed_array,
                 "written in C++ as": n.bindings.get("cpp")}
    choices = [(2,) if of.kind(n) is ParamKind.NUMBER else (INT32, FRAME)
               for n in info.type_params]
    for args in product(*choices):
        t = of.own_type(dict(zip(info.type_params, args)))
        asked[f"copyable at {args}"] = not at.ctx.is_type_non_copyable(t)
        shown = tuple(a if isinstance(a, int) else FixedInt(32) if a == INT32 else ClassType(OBJECT)
                      for a in args)
        told[f"copyable at {args}"] = index.copyable(ClassType(thir.id, shown))
    return asked, told


def builtin_facts(c: Cls, thir: BuiltinDecl) -> tuple[Facts, Facts]:
    assert isinstance(c.info, RecordInfo)
    return ({"type": _Asked(None, c.info, c.at).own_type(), "written in C++ as": Binding(
                BindingKind.TYPE, c.info.native_name or "")},
            {"type": BUILT_IN.get(thir.type), "written in C++ as": thir.bindings.get("cpp")})


def has_default_constructor(c: Cls) -> bool:
    """For every type that its type parameters may stand for."""
    i = c.info
    return isinstance(i, RecordInfo) and not i.is_native and "__init__" not in i.methods \
        and c.at.protocols.type_conforms_to_protocol(
            _Asked(None, i, c.at).own_type(), NominalType("Default", (), is_protocol=True))
