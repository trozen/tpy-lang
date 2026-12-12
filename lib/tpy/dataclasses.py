"""Dataclass macro for TurboPython.

This module implements @dataclass as a compile-time class macro.
It is loaded by the compiler via CPython (not compiled to C++).
"""
__tpy__ = {"mod": "macro"}

from tpyc.macro_api import (
    ClassInfo, FieldInfo, CallMacroContext, MacroArg, MacroError,
    class_macro, call_macro, ast, Expr,
)
from _macro_helpers import (
    ORDER_DUNDERS, build_init, build_eq, build_repr, build_hash, build_order,
)

_MISSING = object()

# Module-level registry: tracks which records were built by @dataclass.
# The class macro writes it; a subclass reads its parent's entry.
_dataclass_records: set[str] = set()


class Field:
    """Descriptor returned by field(). Inspected by @dataclass macro."""

    def __init__(self, *, default=_MISSING, default_factory=_MISSING):
        if default is not _MISSING and default_factory is not _MISSING:
            raise TypeError("cannot specify both 'default' and 'default_factory'")
        if default is _MISSING and default_factory is _MISSING:
            raise TypeError("requires 'default' or 'default_factory'")
        self.default = default
        self.default_factory = default_factory


def field(*, default=_MISSING, default_factory=_MISSING) -> Field:
    """Declare field metadata in @dataclass classes."""
    return Field(default=default, default_factory=default_factory)


def _warn_final_fields(cls: ClassInfo) -> None:
    """A `Final` not wrapped in `ClassVar` is a class constant in TPy, but
    an instance field of a CPython dataclass."""
    for const in cls.class_constants:
        if const.is_final and not const.in_class_var:
            cls.warning(
                f"'{const.name}' is a class constant in TPy, but CPython "
                f"makes a `Final` in a dataclass an instance field; write "
                f"`ClassVar[Final[...]]` to keep it a constant", const.loc)


@class_macro
def dataclass(cls: ClassInfo, *, frozen: bool = False, order: bool = False) -> None:
    """Transform a class into a dataclass with auto-generated methods."""
    cls.is_frozen = frozen

    _warn_final_fields(cls)

    _process_field_defaults(cls)

    # Only inherit fields from parent @dataclass records
    parent_name = cls.parent.name if cls.parent else None
    if parent_name and parent_name in _dataclass_records:
        parent_fields = cls.get_parent_fields()
        _validate_frozen_consistency(cls, frozen)
    else:
        parent_fields = []
    all_fields = parent_fields + cls.fields
    has_parent = len(parent_fields) > 0

    # Synthesize __init__ (silently skipped when the user wrote one --
    # matches CPython, which also defers to an explicit __init__).
    if not cls.has_method("__init__"):
        if not all_fields:
            raise MacroError(
                f"@dataclass class '{cls.name}' must have at least one field annotation"
            )
        _validate_field_order(cls, all_fields)
        init_fn = build_init(cls, parent_fields, cls.fields)
        # CPython's generated __init__ ends with self.__post_init__().
        # Own-only check (not inherited): build_init chains super().__init__(),
        # which already runs an inherited __post_init__ once, so appending here
        # for an inherited hook would double-call it under TPy's static dispatch.
        if cls.has_method("__post_init__"):
            init_fn.body.append(
                ast.expr_stmt(ast.method_call(ast.name("self"), "__post_init__"))
            )
        cls.add_method(init_fn)

    # Synthesize __eq__ (silently skipped when the user wrote one).
    if all_fields and not cls.has_method("__eq__"):
        eq_fn = build_eq(cls, all_fields)
        eq_fn.hides_parent = has_parent
        cls.add_method(eq_fn)

    # Generate __repr__
    if all_fields and not cls.has_method("__repr__"):
        repr_fn = build_repr(cls, all_fields)
        repr_fn.hides_parent = has_parent
        cls.add_method(repr_fn)

    # Generate __hash__ for frozen dataclasses
    if frozen and all_fields and not cls.has_method("__hash__"):
        hash_fn = build_hash(cls, all_fields)
        hash_fn.hides_parent = has_parent
        cls.add_method(hash_fn)

    # Generate ordering methods
    if order and all_fields:
        _synthesize_order_methods(cls, all_fields, has_parent)

    cls.set_match_args([f.name for f in all_fields])
    _dataclass_records.add(cls.name)


def _process_field_defaults(cls: ClassInfo) -> None:
    """Unwrap Field descriptors set by field() calls."""
    for fld in cls.fields:
        if not isinstance(fld.default_obj, Field):
            continue
        spec = fld.default_obj
        if spec.default is not _MISSING:
            fld.set_default(spec.default)
        elif spec.default_factory is not _MISSING:
            factory_name = ast.get_name(spec.default_factory)
            if factory_name is None:
                raise MacroError(
                    "default_factory must be a type name (e.g., list, dict, MyRecord)",
                    loc=fld.loc,
                )
            factory_call = ast.call(factory_name)
            # Preserve source location on the generated call
            factory_call.loc = fld.loc
            fld.set_default(factory_call, is_factory=True)


def _validate_frozen_consistency(cls: ClassInfo, frozen: bool) -> None:
    """Validate frozen/non-frozen consistency across inheritance."""
    result = cls.is_parent_frozen()
    if result is None:
        return
    parent_frozen, parent_name = result
    if parent_frozen and not frozen:
        raise MacroError(
            f"Cannot inherit non-frozen @dataclass '{cls.name}' "
            f"from frozen @dataclass '{parent_name}'"
        )
    if not parent_frozen and frozen:
        raise MacroError(
            f"Cannot inherit frozen @dataclass '{cls.name}' "
            f"from non-frozen @dataclass '{parent_name}'"
        )


def _validate_field_order(cls: ClassInfo, all_fields: list[FieldInfo]) -> None:
    """Validate no non-default field follows a field with default."""
    seen_default = False
    for fld in all_fields:
        if fld.has_default:
            seen_default = True
        elif seen_default:
            raise MacroError(
                f"Field '{fld.name}' without default follows field with default "
                f"in @dataclass class '{cls.name}'",
                loc=fld.loc,
            )


def _synthesize_order_methods(
    cls: ClassInfo, all_fields: list[FieldInfo], has_parent: bool,
) -> None:
    """Add ordering methods for @dataclass(order=True)."""
    for dunder in ORDER_DUNDERS:
        if cls.has_method(dunder):
            raise MacroError(
                f"@dataclass(order=True) cannot overwrite '{dunder}' "
                f"defined in class '{cls.name}'"
            )
    for fn in build_order(cls, all_fields):
        fn.hides_parent = has_parent
        cls.add_method(fn)


# ---------------------------------------------------------------------------
# asdict, astuple: not supported yet (TODO.md "dataclass conversion")
# ---------------------------------------------------------------------------

@call_macro
def asdict(ctx: CallMacroContext, obj: MacroArg) -> Expr:
    ctx.error("asdict() is not supported yet")


@call_macro
def astuple(ctx: CallMacroContext, obj: MacroArg) -> Expr:
    ctx.error("astuple() is not supported yet")
