"""What the compiler decided about a class."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from typing import TypeAlias

from tpyc.type_def_registry import is_array, is_bytes_category, is_str_category
from tpyc.typesys import (
    INT32, FieldInfo, FunctionInfo, NominalType, OwnType, RecordInfo, TpyType, make_list,
)

from tpy_thir import (
    Binding, BindingKind, Bytes, ClassId, ClassType, FieldDecl, Global, GlobalDecl,
    ParamKind, Str, Type,
)

from ..errors import NotSupported
from .functions import is_native, receiver, refuse_form
from .registered import Cls, Func, class_id, line, methods, refuse_kind
from .syntax import TpyExpr
from .type_parameters import param_kinds
from .types import BUILT, own_type, text_of, type_of


# Of a class why a body can have no objects of it, None where it can.
Verdicts: TypeAlias = dict[ClassId, str | None]


def home(c: Cls) -> str | None:
    """The module that declares it, where that is not the one it is known by."""
    found = c.info.defining_module if isinstance(c.info, RecordInfo) else None
    return found if found != class_id(c).module else None


def has_fields(c: Cls) -> bool:
    """Whether what it holds is known, not only by the output."""
    return isinstance(c.info, RecordInfo) and not c.info.is_native


def fields(c: Cls) -> list[FieldDecl]:
    """Without their defaults, which are lowered with the class, see `start_values`."""
    assert isinstance(c.info, RecordInfo)
    return [FieldDecl(f.name, type_of(f.type.wrapped if isinstance(f.type, OwnType) else f.type,
                                      None)) for f in c.info.emitted_fields()]


def start_values(c: Cls) -> Iterator[tuple[str, TpyExpr | None, int | None]]:
    """Of each field with a default and of each variable of the class what it starts with, and its
    line. None: no expression says that."""
    assert isinstance(c.info, RecordInfo)
    for f in (*(f for f in c.info.emitted_fields() if _has_default(f)),
              *c.info.class_constants.values()):
        yield f.name, None if f.is_factory_default else f.default_expr, _line(f)


def class_variables(c: Cls) -> Iterator[GlobalDecl]:
    """Those declared with `ClassVar` or `Final`, which belong to the class and not to its
    objects. Without what they start with, as `fields`."""
    assert isinstance(c.info, RecordInfo)
    return (_class_variable(c, f) for f in c.info.class_constants.values())


def _class_variable(c: Cls, f: FieldInfo) -> GlobalDecl:
    assert isinstance(c.info, RecordInfo)
    id = class_id(c)
    # Only a text that never changes may be declared as a view, and that one is looked at where it
    # stands, however it is declared.
    declared = text_of(f.written_type) or f.written_type
    try:
        t = type_of(declared, None)
    except NotSupported:
        t = None
    if not isinstance(t, BUILT):
        raise NotSupported(_line(f), f"a variable of a class of the type {declared}")
    if f.default_expr is None and c.info.is_native:
        raise NotSupported(_line(f), "a variable of a class with @native")
    return GlobalDecl(Global(id.module, id.name, f.name), t,
                      c.info.is_final_class_constant(f.name))


def field_lines(c: Cls) -> list[tuple[str, int | None]]:
    """Of its variables, too."""
    assert isinstance(c.info, RecordInfo)
    return [(f.name, _line(f)) for f in (*c.info.emitted_fields(),
                                         *c.info.class_constants.values())]


def is_value(c: Cls) -> bool:
    return isinstance(c.info, RecordInfo) and own_type(c).is_value_type()


def is_default_constructible(c: Cls) -> bool:
    """Whether a class without an `__init__` can be made from nothing."""
    if _is_made_from_nothing(c, own_type(c)):
        return True
    some = {ParamKind.ANY: INT32, ParamKind.VALUE: INT32, ParamKind.OBJECT: make_list(INT32),
            ParamKind.NUMBER: 1}
    if _is_made_from_nothing(c, own_type(c, {n: some[k] for n, k in param_kinds(c).items()})):
        raise NotSupported(None, "a constructor that only some type arguments have")
    return False


def _is_made_from_nothing(c: Cls, t: TpyType) -> bool:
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


def why_not(c: Cls, known: Verdicts) -> str | None:
    """Why a body can have no objects of the class; None: it can. That is found out once for each
    class and kept in `known`, for the classes inside this one first."""
    todo = [(c, False)]
    while todo:
        of, is_ready = todo.pop()
        id = class_id(of)
        if is_ready:
            why = next(refused(of, known), None)
            known[id] = why.what if why is not None else None
        elif id not in known:
            # Until its turn: a class in itself is for the check of THIR to tell.
            known[id] = None
            assert isinstance(of.info, RecordInfo)
            inner = (_class_in(of, f.type) for f in of.info.emitted_fields())
            todo += [(of, True), *((i, False) for i in inner if i is not None)]
    return known[class_id(c)]


def refused(c: Cls, known: Verdicts) -> Iterator[NotSupported]:
    """All that `why_not` gives the first one of. The line is None where it is the class as a
    whole."""
    yield from _refused_itself(c)
    assert isinstance(c.info, RecordInfo)
    for f in c.info.emitted_fields():
        if not _can_hold(c, f.type, known):
            yield NotSupported(_line(f), f"a field of the type {f.type}")


def _refused_itself(c: Cls) -> Iterator[NotSupported]:
    """What does not depend on its fields."""
    assert isinstance(c.info, RecordInfo)
    info = c.info
    try:
        refuse_kind(c)
    except NotSupported as e:
        yield e
    for is_it, what in ((info.type_params, "a generic class"),
                        (info.implemented_protocols, "a class with a base class"),
                        ("." in info.name, "a class inside another one"),
                        (is_value(c), "a class whose objects are values")):
        if is_it:
            yield NotSupported(None, what)
    for f in info.class_constants.values():
        try:
            _class_variable(c, f)
        except NotSupported as e:
            yield e
    for m in methods(c):
        try:
            _refuse_method(m, info)
        except NotSupported as e:
            yield e


def _line(f: FieldInfo) -> int | None:
    return f.loc.line if f.loc is not None else None


def _has_default(f: FieldInfo) -> bool:
    return f.default_expr is not None or f.default_value is not None or f.is_factory_default


def _can_hold(c: Cls, t: TpyType, known: Verdicts) -> bool:
    """Whether a field of the type is one that a body knows: a built-in value, or an object of a
    class that a body can have objects of."""
    inner = _class_in(c, t)
    if inner is not None:
        return known[class_id(inner)] is None
    try:
        return isinstance(type_of(t, None), BUILT)
    except NotSupported:
        return False


def _class_in(c: Cls, t: TpyType) -> Cls | None:
    """The class of the program that a field of the type holds an object of."""
    try:
        found = type_of(t, None)
    except NotSupported:
        return None
    info = c.at.ctx.registry.get_record_for_type(t)
    return Cls(info, c.at) if isinstance(found, ClassType) and isinstance(info, RecordInfo) \
        and not info.is_native else None


# The special methods that a program can have: a body calls them, with an operator or by name, but
# for `__del__`, which runs where an object ends.
_SPECIAL = frozenset({"__init__", "__eq__", "__ne__", "__lt__", "__le__", "__gt__", "__ge__",
                      "__bool__", "__len__", "__getitem__", "__setitem__", "__del__"})


def _is_pair(methods: Sequence[FunctionInfo]) -> bool:
    """Whether these are what the analysis makes of one method with `@auto_readonly`, or of one
    `__getitem__` that gives an object: one for an object that may be changed, one for a
    readonly one."""
    return sorted(m.is_auto_readonly_mutable_clone for m in methods) == [False, True]


def _refuse_method(f: Func, of: RecordInfo) -> None:
    assert isinstance(f.info, FunctionInfo)
    i = f.info
    same = of.methods.get(i.name, ())
    refuse_form(f)
    for is_it, what in (
            (i.is_property_getter or i.is_property_setter, "a property"),
            (i.is_staticmethod, "a static method"),
            (is_native(f), "a method with @native"),
            (i.name.startswith("__") and i.name.endswith("__") and i.name not in _SPECIAL,
             f"the method {i.name}"),
            (receiver(f) == "owned", "a method that takes its object over"),
            (len(same) > 1 and not _is_pair(same), "several methods of one name")):
        if is_it:
            raise NotSupported(line(f), what)
