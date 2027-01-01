"""The compiler's types as THIR types, alone and where a parameter or a result stands."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import TypeAlias

from tpyc.parse.nodes import visible_type_params
from tpyc.type_def_registry import (
    is_big_int_type, is_bool_type, is_char_type, is_enum_type, is_float_category, is_varargs,
    protocol_info_of, type_def_of,
)
from tpyc.typesys import (
    BYTES, FLOAT32, STR, CallableType, LiteralType, MethodSignature, NominalType, NoneType,
    OptionalType, OwnType, PendingViewType, ProtocolInfo, PtrType, ReadonlyType, RefType, SelfType,
    TpyType, TupleType, TypeParamRef, UnionType, unwrap_qualifiers, view_family_of,
)

from tpy_thir import (
    NUMBERS, SELF, BigInt, Bool, Borrowed, Bytes, Char, ClassType, FixedInt, Float, ParamKind, Ref,
    Str, Type, TypeParam, TypeVar,
)

from ..errors import MissingFact, NotSupported
from .registered import Cls, Func, class_id, id_of, is_protocol, line, refuse_kind
from .type_parameters import bounds, param_kinds

# In what a type stands: a type parameter means what it does there.
Where: TypeAlias = Func | Cls | None

# The value types that a body and the fields of an object may have so far.
BUILT = (*NUMBERS, Bool, Str, Bytes)


@dataclass(frozen=True)
class Slot:
    """What a parameter or a result holds. `protocol`: what it is declared
    with, in place of a type; `elements`: it wants the elements of what it is
    given handed over. `owned`: it takes the value over. `readonly`: nothing is
    changed through it."""
    type: Type | None
    protocol: ClassType | None = None
    elements: bool = False
    owned: bool = False
    readonly: bool = False


_NO_TYPE: Mapping[type, str] = {
    TupleType: "a tuple", OptionalType: "an Optional", UnionType: "a union", PtrType: "a Ptr",
    CallableType: "a function as a value", LiteralType: "a Literal type",
    NoneType: "None as the type of a value",
}


def _builtin(t: TpyType) -> Type | None:
    """The THIR type of its own that a built-in class has."""
    if is_big_int_type(t):
        return BigInt()
    if is_bool_type(t):
        return Bool()
    if is_char_type(t):
        return Char()
    if is_float_category(t):
        return Float(32 if t == FLOAT32 else 64)
    if t == STR:
        return Str()
    if t == BYTES:
        return Bytes()
    d = type_def_of(t)
    traits = d.int_traits if d is not None else None
    return FixedInt(traits.bits, traits.signed) if traits is not None else None


def self_type(c: Cls) -> Type:
    """An object of the class, by its own type parameters, or what has the
    protocol."""
    if isinstance(c.info, ProtocolInfo):
        return SELF
    return _builtin(own_type(c)) or ClassType(class_id(c), tuple(map(TypeVar, c.info.type_params)))


def as_owned(t: TpyType) -> TpyType:
    """`str` or `bytes` where the analysis wants to hold one as a view if it can. That is decided
    after the lowering here, and is no part of the type."""
    return t.family.owned_type if isinstance(t, PendingViewType) else t


def text_of(t: TpyType) -> TpyType | None:
    """`str` or `bytes` where `t` is the view of one. The analysis settles on that for a local
    variable or a constant where it can, which is no part of the type here. A view that the
    program asks for is refused where it is made."""
    bare = unwrap_qualifiers(t)
    owned = as_owned(bare)
    if owned is not bare:
        return owned
    family = view_family_of(bare)
    return family.owned_type if family is not None and bare == family.view_type else None


def _own_params(c: Cls) -> list[TypeParamRef]:
    kinds = visible_type_params(c.info) or {}
    return [TypeParamRef(n, c.info.type_param_bounds.get(n), kinds[n]) for n in c.info.type_params]


def own_type(c: Cls, args: Mapping[str, TpyType | int] = {}) -> NominalType:
    """The class with its own type parameters, but for those in `args`."""
    t = NominalType(c.info.name, tuple(args.get(p.name, p) for p in _own_params(c)),
                    _module_qname=c.info.qualified_name())
    # An analyzer that does not know a class answers "no" about it, in silence.
    if c.at.ctx.registry.get_record_for_type(t) is not c.info:
        raise MissingFact(None, f"analyzer that knows {t}", "registration")
    return t


def slot_of(f: Func, t: TpyType, readonly: bool = False) -> Slot:
    """A type where a parameter or a result stands: an object the function does
    not take over is a reference there."""
    # What a protocol asks for does not mark what it lends.
    lent = isinstance(f.info, MethodSignature)
    owned = False
    while isinstance(t, (RefType, ReadonlyType, OwnType)):
        lent |= isinstance(t, RefType)
        readonly |= isinstance(t, ReadonlyType)
        owned |= isinstance(t, OwnType)
        t = t.wrapped
    both = NotSupported(line(f), "readonly over a value that is handed over")
    found = type_of(t, f)
    if isinstance(t, NominalType) and t.is_protocol:
        assert isinstance(found, ClassType)
        protocol = protocol_info_of(t)
        if protocol is None:
            raise MissingFact(line(f), f"declaration of {t}", "registration")
        refuse_kind(Cls(protocol, f.at))
        if owned and readonly:
            raise both
        return Slot(None, found, owned=owned, readonly=readonly)
    if _is_value(t, f):
        return Slot(found, owned=owned)
    if owned and readonly:
        raise both
    if is_open(t, f):
        # Only a parameter says beside its type that it takes the value over.
        if readonly:
            raise NotSupported(line(f), f"a protocol whose method has readonly[{t}]")
        return Slot(found, owned=owned)
    if owned:
        return Slot(found, owned=owned)
    if not (lent or readonly):
        raise MissingFact(line(f), f"answer whether {t} is lent or handed over", "registration")
    return Slot(_lent(t, f, readonly), readonly=readonly)


def type_params(where: Func | Cls) -> tuple[TypeParam, ...]:
    scopes = bounds(where)
    declared = {n: next((b[n] for b in scopes if n in b), None) for n in param_kinds(where)}
    return tuple(TypeParam(n, kind, type_of(b, where) if (b := declared[n]) is not None else None)
                 for n, kind in param_kinds(where).items())


def extends(c: Cls) -> tuple[ClassType, ...]:
    """The protocols that one asks for beside its own methods."""
    assert isinstance(c.info, ProtocolInfo)
    found = [type_of(t, c) for t in c.info.parent_protocols]
    assert all(isinstance(t, ClassType) for t in found)
    return tuple(t for t in found if isinstance(t, ClassType))


def _is_value(t: TpyType, f: Where) -> bool:
    if isinstance(t, TypeParamRef) and f is not None:
        return param_kinds(f).get(t.name) is ParamKind.VALUE
    return t.is_value_type()


def _owner(f: Where) -> Cls | None:
    return f.owner if isinstance(f, Func) else f


def _line(f: Where) -> int | None:
    return line(f) if isinstance(f, Func) else None


def is_open(t: TpyType, f: Where) -> bool:
    """The type parameter of a protocol, in what it asks for: whoever uses the
    protocol says whether a reference stands for it."""
    owner = _owner(f)
    return isinstance(t, TypeParamRef) and owner is not None and is_protocol(owner)


def _lent(t: TpyType, f: Where, readonly: bool) -> Type:
    """The reference to an object."""
    found = type_of(t, f)
    return (Borrowed if isinstance(found, TypeVar) else Ref)(found, readonly)


def type_of(t: TpyType, f: Where) -> Type:
    at, owner = _line(f), _owner(f)
    if type(t) in _NO_TYPE:
        raise NotSupported(at, _NO_TYPE[type(t)])
    if isinstance(t, TypeParamRef):
        return TypeVar(t.name)
    if isinstance(t, SelfType) and owner is not None:
        return self_type(owner)
    if is_enum_type(t):
        raise NotSupported(at, "an enum")
    if not isinstance(t, NominalType):
        raise NotSupported(at, f"the type {t}")
    if is_varargs(t):
        raise NotSupported(at, "a parameter that takes any number of arguments")
    builtin = _builtin(t)
    if builtin is not None:
        return builtin
    argument = _handed if t.is_protocol else _held
    return ClassType(id_of(t), tuple(
        a if isinstance(a, int) else argument(a, f) for a in t.type_args))


def _held(t: TpyType, f: Where) -> Type:
    """A type argument of a class that holds such values itself."""
    # One that is told to take them over is another class than one that is not.
    if isinstance(t, OwnType) and _is_value(t.wrapped, f):
        t = t.wrapped
    if isinstance(t, (OwnType, ReadonlyType, RefType)):
        raise NotSupported(_line(f),
                           f"a class whose type argument is {t}")
    return type_of(t, f)


def _handed(t: TpyType, f: Where) -> Type:
    """A type argument of a protocol: what its methods hand out, so an object is
    lent unless it says that it is handed over."""
    readonly = own = False
    while isinstance(t, (OwnType, ReadonlyType, RefType)):
        readonly |= isinstance(t, ReadonlyType)
        own |= isinstance(t, OwnType)
        t = t.wrapped
    if _is_value(t, f):
        return type_of(t, f)
    if (own or readonly) and is_open(t, f) or own and readonly:
        raise NotSupported(_line(f),
                           f"a protocol whose type argument is {'Own' if own else 'readonly'}[{t}]")
    return type_of(t, f) if own or is_open(t, f) else _lent(t, f, readonly)
