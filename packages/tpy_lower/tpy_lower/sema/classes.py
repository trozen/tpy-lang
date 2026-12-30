"""What the compiler decided about a class."""

from __future__ import annotations

from collections.abc import Iterator

from tpyc.type_def_registry import is_array, is_bytes_category, is_str_category
from tpyc.typesys import (
    INT32, FieldInfo, FunctionInfo, NominalType, OwnType, RecordInfo, TpyType, make_list,
)

from tpy_thir import Binding, BindingKind, Bytes, ParamKind, Str, Type

from ..errors import NotSupported
from .functions import is_native, receiver, refuse_form
from .registered import Cls, Func, class_id, line, methods, refuse_kind
from .type_parameters import param_kinds
from .types import BUILT, own_type, type_of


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


def field_lines(c: Cls) -> list[tuple[str, int | None]]:
    assert isinstance(c.info, RecordInfo)
    return [(f.name, _line(f)) for f in c.info.emitted_fields()]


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


def copyable(c: Cls) -> tuple[str, ...] | None:
    """The type parameters whose types have to be copyable for an object of it to
    be; None: no object of it is."""
    assert isinstance(c.info, RecordInfo)
    if c.info.is_nocopy:
        return None
    return tuple(n for n in c.info.type_params if n in c.info.nocopy_params)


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


def refused(c: Cls) -> Iterator[NotSupported]:
    """All that keeps a body from having objects of the class. The line is None where it is
    the class as a whole."""
    assert isinstance(c.info, RecordInfo)
    info = c.info
    try:
        refuse_kind(c)
    except NotSupported as e:
        yield e
    inits = info.methods.get("__init__", [])
    for is_it, what in ((info.type_params, "a generic class"),
                        (info.implemented_protocols, "a class with a base class"),
                        ("." in info.name, "a class inside another one"),
                        (is_value(c), "a class whose objects are values"),
                        (info.declared_nocopy, "@nocopy"),
                        (not inits, "a class without __init__")):
        if is_it:
            yield NotSupported(None, what)
    for f in info.class_constants.values():
        yield NotSupported(_line(f), "a variable of a class")
    yield from _refused_fields(info)
    for m in methods(c):
        try:
            _refuse_method(m, info)
        except NotSupported as e:
            yield e


def _line(f: FieldInfo) -> int | None:
    return f.loc.line if f.loc is not None else None


def _refused_fields(info: RecordInfo) -> Iterator[NotSupported]:
    for f in info.emitted_fields():
        at = _line(f)
        if f.default_expr is not None or f.default_value is not None or f.is_factory_default:
            yield NotSupported(at, "a default of a field")
        try:
            known = isinstance(type_of(f.type, None), BUILT)
        except NotSupported:
            known = False
        if not known:
            yield NotSupported(at, f"a field of the type {f.type}")


def _refuse_method(f: Func, of: RecordInfo) -> None:
    assert isinstance(f.info, FunctionInfo)
    i = f.info
    refuse_form(f)
    for is_it, what in (
            (i.is_property_getter or i.is_property_setter, "a property"),
            (i.is_staticmethod, "a static method"),
            (is_native(f), "a method with @native"),
            (i.name.startswith("__") and i.name.endswith("__") and i.name != "__init__",
             f"the method {i.name}"),
            (receiver(f) == "owned", "a method that takes its object over"),
            (len(of.methods.get(i.name, ())) > 1, "several methods of one name")):
        if is_it:
            raise NotSupported(line(f), what)
