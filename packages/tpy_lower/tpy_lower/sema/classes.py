"""What the compiler decided about a class."""

from __future__ import annotations

from tpyc.type_def_registry import is_array, is_bytes_category, is_str_category
from tpyc.typesys import (
    INT32, ConcreteFrameType, NominalType, OwnType, RecordInfo, TpyType, make_list,
)

from tpy_thir import Binding, BindingKind, Bytes, ParamKind, Str, Type

from ..errors import NotSupported
from .registered import Cls, class_id
from .type_parameters import param_kinds
from .types import own_type, type_of


def home(c: Cls) -> str | None:
    """The module that declares it, where that is not the one it is known by."""
    found = c.info.defining_module if isinstance(c.info, RecordInfo) else None
    return found if found != class_id(c).module else None


def has_fields(c: Cls) -> bool:
    """Whether what it holds is known, not only by the output."""
    return isinstance(c.info, RecordInfo) and not c.info.is_native


def fields(c: Cls) -> list[tuple[str, Type]]:
    assert isinstance(c.info, RecordInfo)
    out = []
    for f in c.info.emitted_fields():
        t = f.type.wrapped if isinstance(f.type, OwnType) else f.type
        out.append((f.name, type_of(t, None)))
    return out


def has_own_defaults(c: Cls) -> bool:
    """Whether a field is declared with a default, beside the one of its type."""
    return isinstance(c.info, RecordInfo) and any(
        f.default_expr is not None or f.default_value is not None or f.is_factory_default
        for f in c.info.emitted_fields())


def is_value(c: Cls) -> bool:
    return isinstance(c.info, RecordInfo) and own_type(c).is_value_type()


def is_default_constructible(c: Cls) -> bool:
    """Whether a class without an `__init__` can be made from nothing."""
    if _has_default(c, own_type(c)):
        return True
    some = {ParamKind.ANY: INT32, ParamKind.VALUE: INT32, ParamKind.OBJECT: make_list(INT32),
            ParamKind.NUMBER: 1}
    if _has_default(c, own_type(c, {n: some[k] for n, k in param_kinds(c).items()})):
        raise NotSupported(None, "a constructor that only some type arguments have")
    return False


def _has_default(c: Cls, t: TpyType) -> bool:
    return c.at.protocols.type_conforms_to_protocol(
        t, NominalType("Default", (), is_protocol=True))


# A generator object, which no program can copy.
_ONE_OF_A_KIND = ConcreteFrameType("Iterator", (INT32,), is_protocol=True)


def copyable(c: Cls) -> tuple[str, ...] | None:
    """The type parameters whose types have to be copyable for an object of it to
    be; None: no object of it is."""
    assert isinstance(c.info, RecordInfo)
    if c.info.copy_deleted:
        return None
    if is_value(c):
        return ()  # a view of what cannot be copied can be
    if c.at.ctx.is_type_non_copyable(own_type(c)):
        return None
    return tuple(n for n, k in param_kinds(c).items() if k is not ParamKind.NUMBER
                 and c.at.ctx.is_type_non_copyable(own_type(c, {n: _ONE_OF_A_KIND})))


def carries_ref(c: Cls) -> bool:
    return isinstance(c.info, RecordInfo) and c.info.is_borrowing_view


def is_fixed_array(c: Cls) -> bool:
    return isinstance(c.info, RecordInfo) and is_array(own_type(c))


def like(c: Cls) -> Type | None:
    """The built-in type whose values its objects convert from and to."""
    if not isinstance(c.info, RecordInfo):
        return None
    t = own_type(c)
    return Str() if is_str_category(t) else Bytes() if is_bytes_category(t) else None


def class_binding(c: Cls) -> Binding | None:
    native = c.info.native_name if isinstance(c.info, RecordInfo) else None
    return Binding(BindingKind.TYPE, native) if native is not None else None
