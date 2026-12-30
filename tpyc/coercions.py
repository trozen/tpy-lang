"""Type coercion registry for TurboPython."""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import Enum
from typing import AbstractSet, Callable, NamedTuple, Optional

from .typesys import (
    BIGINT, FLOAT,
    TpyType, IntLiteralType, FloatLiteralType, LiteralType, repr_shape,
    NominalType, PtrType, OptionalType, OwnType, is_readonly_ptr,
    is_readonly_span, PendingListType, TypeParamRef, TypeParamKind, ReadonlyType,
    is_integer_type, unwrap_own, unwrap_readonly, AnyType, same_base_type,
    VIEW_TYPE_FAMILIES, INT_TYPE_ARG_MAX,
    VoidType, CallableType, PendingViewType, TupleType, UnionType,
    ViewTypeFamily, unwrap_ref_type, contains_type_param,
    view_family_of, holds_borrowing_view, contains_reference_type,
    result_lends, returns_storage_form,
)
from .parse.nodes import TpyCoerce, TpyExpr
from .type_def_registry import (
    is_array, is_span, is_list, is_dict, is_set, int_traits_of, float_traits_of,
    is_fixed_int_type, is_big_int_type, is_float64_type, is_float32_type,
    is_float_category, is_bool_type,
    is_char_type, is_str_type, is_string_type, is_str_view_type,
    is_bytes_type, is_bytearray_type, is_bytes_view_type,
    is_basic_slice_type, is_slice_type, view_to_owned_conv,
    has_view_param_form,
)


class CoercionContext(Enum):
    """Context in which a type coercion is being applied."""
    ASSIGN = "assign"
    INIT = "init"
    ARG = "arg"
    RETURN = "return"

    @property
    def verb(self) -> str:
        """What a value is in this context: `passed` as an argument."""
        return _CONTEXT_WORDS[self][0]

    @property
    def slot(self) -> str:
        """The slot a value goes to in this context, as a diagnostic names
        it: `the parameter`."""
        return _CONTEXT_WORDS[self][1]


_CONTEXT_WORDS = {
    CoercionContext.ARG: ("passed", "the parameter"),
    CoercionContext.RETURN: ("returned", "the return type"),
    CoercionContext.INIT: ("bound", "the variable"),
    CoercionContext.ASSIGN: ("stored", "the target"),
}


# A type-side matcher: predicate that identifies the actual/expected side.
# Used by `Coercion.from_type` / `Coercion.to_type` as a coarse pre-filter;
# finer discrimination (e.g. element equality, readonly-ness) belongs in
# `Coercion.type_match`.
TypeMatcher = Callable[[TpyType], bool]


def _is(cls: type) -> TypeMatcher:
    """Build a TypeMatcher that checks isinstance against a class."""
    return lambda t: isinstance(t, cls)


def _match_any_side(_: TpyType) -> bool:
    return True


def _match_any(_: TpyType, __: TpyType) -> bool:
    return True


def _int_type_param_match(actual: TpyType, expected: TpyType) -> bool:
    """Check if actual is an INT TypeParamRef."""
    return isinstance(actual, TypeParamRef) and actual.kind == TypeParamKind.INT


def _int_type_param_to_fixed_number(e: str, _a: TpyType, b: TpyType,
                                    _c: CoercionContext) -> str:
    # An INT type argument is any `std::size_t`, so a target that cannot hold
    # 0..2**64-1 checks the read; the C++ compiler folds the check away for an
    # in-range constant.
    b = int_payload(b)
    traits = int_traits_of(b)
    if traits is not None and not (traits.min_value <= 0
                                   and traits.max_value >= INT_TYPE_ARG_MAX):
        return f"::tpy::int_cast_check<{b.to_cpp()}>({e})"
    return f"static_cast<{b.to_cpp()}>({e})"


def int_literal_fits_fixed_int(lit: TpyType, target: TpyType) -> bool:
    """check_range for int_literal_to_fixed_int: literal value (if known) must
    fit in the target fixed-int's range."""
    if not isinstance(lit, IntLiteralType):
        return False
    tr = int_traits_of(target)
    if tr is None:
        return False
    return lit.value is None or (tr.min_value <= lit.value <= tr.max_value)


def _int_literal_value(t: TpyType) -> bool:
    return isinstance(t, LiteralType) and t.is_int_base()


def literal_values_fit(lit: TpyType, target: TpyType) -> bool:
    """Every value of an int `Literal[...]` fits the fixed-int target."""
    tr = int_traits_of(target)
    return (tr is not None and isinstance(lit, LiteralType)
            and all(tr.min_value <= v.value <= tr.max_value
                    for v in lit.values))


def _literal_value_cast(e: str, lit: TpyType, target: TpyType) -> str:
    """A value sema proved one of a literal's, every one of which the
    target holds at its width: a cast of its fixed-width or float storage,
    an unchecked extract of its `BigInt` one."""
    if is_big_int_type(lit):
        return f"({e}).to_fixed_trunc<{target.to_cpp()}>()"
    return f"static_cast<{target.to_cpp()}>({e})"


def float_literal_fits_float(lit: TpyType, target: TpyType) -> bool:
    """check_range for float_literal_to_float32: a known finite literal
    value must round to a finite value of the target float type; an
    infinite or NaN one stays what it is."""
    if not isinstance(lit, FloatLiteralType):
        return False
    tr = float_traits_of(target)
    if tr is None:
        return False
    v = lit.value
    if v is None or math.isinf(v) or math.isnan(v):
        return True
    return not math.isinf(tr.rounded(v))


def literal_range_error(lit: TpyType, target: TpyType) -> str:
    """The refusal of a literal a range-checked row does not fit (its
    `check_range`): the literal as written, sign included, and the target's
    range, from its traits."""
    if isinstance(lit, FloatLiteralType):
        ftr = float_traits_of(target)
        assert ftr is not None and lit.value is not None
        hi = ftr.spell(ftr.max_finite)
        return (f"Float literal {lit.value!r} is outside {target} range "
                f"[-{hi}, {hi}]")
    itr = int_traits_of(target)
    assert itr is not None and isinstance(lit, IntLiteralType)
    return (f"Integer literal {lit.value} is outside {target} range "
            f"[{itr.min_value}, {itr.max_value}]")


def _is_safe_widening(actual: TpyType, expected: TpyType) -> bool:
    """Check if actual fixed-int can safely widen to expected fixed-int."""
    a = int_traits_of(actual)
    b = int_traits_of(expected)
    if a is None or b is None:
        return False
    if a == b:
        return False
    if a.signed == b.signed:
        return a.bits < b.bits
    # Unsigned -> signed: need strictly more bits (e.g. uint8 -> int16)
    if not a.signed and b.signed:
        return a.bits < b.bits
    return False


def int_payload(slot: TpyType) -> TpyType:
    """The integer type a narrowing converts to: an optional slot's payload
    (the optional wraps the converted value implicitly)."""
    slot = unwrap_readonly(slot)
    if isinstance(slot, OwnType):
        slot = unwrap_readonly(slot.wrapped)
    if isinstance(slot, OptionalType):
        slot = unwrap_readonly(slot.inner)
    return slot


def _narrowing_rendered_at_site(e: str, _a: TpyType, _b: TpyType,
                                _c: CoercionContext) -> str:
    raise AssertionError(
        "a checked integer narrowing renders at its node "
        "(TypeCompatibility.site_coercion)")


def _spanlike_to_span_match(actual: TpyType, expected: TpyType) -> bool:
    """Check if actual type (extending Spannable[T]) can coerce to Span[T]/ReadOnlySpan[T]."""
    if not is_span(expected):
        return False
    # Span[readonly[T]] and readonly[container] cannot coerce to mutable Span (const violation)
    expected_is_readonly = is_readonly_span(expected)
    if is_span(actual) and is_readonly_span(actual) and not expected_is_readonly:
        return False
    if isinstance(actual, ReadonlyType) and not expected_is_readonly:
        return False
    actual_elem = actual.get_element_type()
    if actual_elem is None:
        return False
    expected_elem = unwrap_readonly(expected.type_args[0])

    # PendingListType is an internal compiler type that resolves to list (which extends Spannable).
    # Handle it directly since it's not in the module system.
    if isinstance(actual, PendingListType):
        if actual_elem == expected_elem:
            return True
        # IntLiteral elements coerce to any fixed-width int or BigInt
        if isinstance(actual_elem, IntLiteralType) and is_integer_type(expected_elem):
            return True
        return False

    # Check if actual is a builtin type that implements Spannable[T].
    # These are compiler-internal types with known span coercion support.
    if not (is_array(actual) or is_list(actual)):
        return False
    if actual_elem == expected_elem:
        return True
    if isinstance(actual_elem, IntLiteralType) and is_integer_type(expected_elem):
        return True
    return False


class OperandStorage(Enum):
    """Whether a coercion's result is its operand's storage: READS hands
    back the operand's storage (a view conversion, a `Ptr` deref, a pointer
    conversion), COPIES is a value of its own pointing into nothing of the
    operand's (a built value, a numeric widening, a store into `Any`),
    STATIC a view of static storage, nothing of the operand's (a `char`'s
    one-character string), UNKNOWN says neither."""
    READS = "reads"
    COPIES = "copies"
    STATIC = "static"
    UNKNOWN = "unknown"


# Convenience matchers for the Ptr-shape rules (kept readable as helpers).
def _is_user_record(t: TpyType) -> bool:
    return isinstance(t, NominalType) and t.is_user_record


def _is_mutable_ptr(t: TpyType) -> bool:
    return isinstance(t, PtrType) and not is_readonly_ptr(t)


def _is_readonly_ptr_match(t: TpyType) -> bool:
    return isinstance(t, PtrType) and is_readonly_ptr(t)


@dataclass(frozen=True)
class Coercion:
    """A type coercion rule.

    `from_type` / `to_type` are predicates on a single type (coarse pre-filter).
    `type_match` is an optional finer two-sided predicate.
    """
    name: str
    from_type: TypeMatcher
    to_type: TypeMatcher
    type_match: Callable[[TpyType, TpyType], bool] = _match_any
    contexts: Optional[set[CoercionContext]] = None
    requires_lvalue: bool = False
    requires_mutable_lvalue: bool = False
    forbid_return_local: bool = False
    # Lossless coercion safe for protocol return type matching.
    protocol_safe: bool = False
    # Lossless widening (actual->expected) at a container element position:
    # iterating actual yields values that widen implicitly into expected.
    # "Lossless" follows Python/CPython's informal notion: large fixed-ints
    # to float32 and BigInt to float/float32 lose mantissa precision but are
    # still considered widenings at this position (same as implicit int->float
    # promotion in Python arithmetic).
    widening_safe: bool = False
    # A `widening_safe` row C++ performs implicitly and that cannot raise,
    # so a call through a callable value can make it
    # (`widens_without_check`). BigInt -> float / float32 is not one:
    # CPython raises OverflowError for a huge int.
    widens_unchecked: bool = False
    check_range: Optional[Callable[[TpyType, TpyType], bool]] = None
    # An integer into a fixed-width slot that does not hold every value of
    # the source type: the render checks the range at run time
    # (OverflowError). Overload ranking counts these as narrowing.
    narrows_checked: bool = False
    # Address-taking coercions (`&{expr}`) produce a Ptr that is unconditionally
    # non-null. Consumers can elide the deref null-check, same as for `take_ptr`.
    produces_non_null_ptr: bool = False
    # The codegen BUILDS a fresh value (`(x).to_fixed_check<int32_t>()`,
    # `std::string(::tpy::char_to_str(c))`) because C++ has no implicit
    # conversion for the pair. Two consequences every sink reads off this one
    # fact: the render must be SPELLED wherever it lands -- including a
    # list/tuple literal element, which the aggregate codegen otherwise emits
    # against the expected C++ type and silently drops (a dropped char->str
    # leaves `std::vector<std::string>{c}`, which resolves to the SIZE ctor) --
    # and what it spells is a prvalue, never an alias of the source, so it is
    # an rvalue at every position and an owning slot needs no copy/move
    # cascade for it. Rules whose render is C++-implicit or position-dependent
    # must stay out: spelling one here would double-convert.
    builds_fresh_value: bool = False
    # Admitted only where the destination BORROWS what it is handed: the rule
    # binds a buffer it does not own, so an owning sink (a field, a container
    # element, an `Own[...]` slot, or any sink that is not a plain argument)
    # must not take it. Where an owning sibling row exists the owning sink
    # falls through to it; where none does, the program has to spell the copy
    # (`borrow_only_veto` is what says so). `contexts` cannot express this --
    # the owning verdict is not a context: a borrowing parameter, an
    # `Own[...]` parameter and a container element all arrive here as
    # CoercionContext.ARG.
    borrow_only: bool = False
    # The codegen is a single wrap around its operand that reads neither the
    # coercion context nor the operand's text, so the render can be computed
    # once as a `{0}` template. THIR carries no CoercionContext, so that is
    # the only shape the lowering can pre-render; a row that reads either
    # (`str_to_string`'s literal test, the optional-view statement expression)
    # must stay out.
    context_free_wrap: bool = False
    # The result is a view of the operand's buffer, rendered as the bare
    # operand (C++ converts it to the view at the slot), so the operand's own
    # render is all the position sees.
    view_of_bare_operand: bool = False
    # The operand is an Optional the rule converts whole, None included: it
    # is read without the None check a use of its payload takes.
    takes_whole_optional: bool = False
    codegen: Callable[[str, TpyType, TpyType, CoercionContext], str] = lambda expr, _a, _e, _c: expr
    # THE pass-through fact (`OperandStorage`), as the rule states it; a
    # rule that builds a value or widens a number copies (`operand_storage`).
    operand: OperandStorage = OperandStorage.UNKNOWN

    @property
    def operand_storage(self) -> OperandStorage:
        if self.operand is not OperandStorage.UNKNOWN:
            return self.operand
        if self.builds_fresh_value or self.widening_safe:
            return OperandStorage.COPIES
        return OperandStorage.UNKNOWN


# Optional[StrView] <-> Optional[str]: plain `Optional[str]` params at ARG
# lower to `std::optional<std::string_view>`, so the transfer is identity;
# `Own[Optional[str]]` params and non-ARG contexts target
# `std::optional<std::string>` and need per-element materialization, through
# a statement expression that evaluates the source once.
OPTIONAL_STRVIEW_TO_STR = Coercion(
    name="optional_strview_to_str",
    takes_whole_optional=True,
    from_type=lambda t: isinstance(t, OptionalType) and is_str_view_type(t.inner),
    to_type=lambda t: isinstance(t, OptionalType) and is_str_type(t.inner),
    codegen=lambda e, _a, b, c: (
        e if c == CoercionContext.ARG and not isinstance(b, OwnType)
        else (f"({{ auto __ov = ({e}); "
              f"__ov ? std::make_optional(std::string(*__ov)) : std::nullopt; }})")
    ),
)


OPTIONAL_STR_TO_STRVIEW = Coercion(
    name="optional_str_to_strview",
    takes_whole_optional=True,
    operand=OperandStorage.READS,
    from_type=lambda t: isinstance(t, OptionalType) and is_str_type(t.inner),
    to_type=lambda t: isinstance(t, OptionalType) and is_str_view_type(t.inner),
    codegen=lambda e, _a, b, c: (
        e if c == CoercionContext.ARG and not isinstance(b, OwnType)
        else (f"({{ auto __ov = ({e}); "
              f"__ov ? std::make_optional(std::string_view(*__ov)) : std::nullopt; }})")
    ),
)


# An integer inside an Optional converts into a wider integer, a float into a
# wider float, the whole Optional at once. An integer does not become a float,
# though the plain one does: nothing keeps an undeclared container of Optional
# numbers to one kind, so the change would be silent there.
OPTIONAL_WIDEN = Coercion(
    name="optional_widen",
    widening_safe=True,
    takes_whole_optional=True,
    from_type=lambda t: isinstance(t, OptionalType),
    to_type=lambda t: isinstance(t, OptionalType),
    type_match=lambda a, e: _widens_in_family(a.inner, unwrap_own(e.inner)),
    context_free_wrap=True,
    codegen=lambda e, _a, b, _c: f"static_cast<{b.to_cpp()}>({e})",
)


# A union converted into a different one. The member check returns it; it is not
# in the table. No lowering builds it, so the program is refused there
# (BUGS.md#union-to-other-member-set-unconverted).
UNION_WIDEN = Coercion(
    name="union_widen",
    from_type=_is(UnionType),
    to_type=_is(UnionType),
    operand=OperandStorage.COPIES,
    codegen=lambda e, _a, _b, _c: e,
)


# NOTE: Order matters; higher priority first for overlapping rules.
COERCIONS: list[Coercion] = [
    # INT type parameter coercions (compile-time constants)
    Coercion(
        name="int_type_param_to_fixed_number",
        from_type=_is(TypeParamRef),
        to_type=lambda t: is_fixed_int_type(t) or is_float_category(t),
        type_match=_int_type_param_match,
        context_free_wrap=True,
        codegen=_int_type_param_to_fixed_number,
    ),
    Coercion(
        name="int_type_param_to_bigint",
        from_type=_is(TypeParamRef),
        to_type=is_big_int_type,
        type_match=_int_type_param_match,
        context_free_wrap=True,
        # The constant is a `std::size_t`: through uint64 it keeps every value.
        codegen=lambda e, _a, _b, _c: f"::tpy::BigInt(static_cast<uint64_t>({e}))",
    ),

    # Integer literal to any fixed-width integer (range-checked)
    Coercion(
        name="int_literal_to_fixed_int",
        from_type=_is(IntLiteralType),
        to_type=is_fixed_int_type,
        check_range=int_literal_fits_fixed_int,
    ),

    # An int `Literal[...]` value to a fixed width narrower than its storage
    # type: only when every value of the set fits, so the cast never truncates.
    Coercion(
        name="int_literal_value_to_fixed_int",
        from_type=_int_literal_value,
        to_type=is_fixed_int_type,
        type_match=literal_values_fit,
        context_free_wrap=True,
        codegen=lambda e, a, b, _c: _literal_value_cast(e, a, b),
    ),

    # Integer literal to BigInt (always valid)
    Coercion(
        name="int_literal_to_bigint",
        from_type=_is(IntLiteralType),
        to_type=is_big_int_type,
    ),

    # Widening between fixed-width integers (e.g. int8 -> int32, uint8 -> int16)
    Coercion(
        name="fixed_int_widening",
        from_type=is_fixed_int_type,
        to_type=is_fixed_int_type,
        type_match=_is_safe_widening,
        widening_safe=True,
        widens_unchecked=True,
        context_free_wrap=True,
        codegen=lambda e, _a, b, _c: f"static_cast<{b.to_cpp()}>({e})",
    ),

    # Any other fixed width into a fixed-width slot (narrower, or a sign
    # change): checked at run time. C++ would convert the pair implicitly
    # by wrapping, so the check must be spelled wherever the value lands:
    # sema renders it at the node as the target's constructor `int8(x)`
    # does (`TypeCompatibility.site_coercion`), never off the bare row.
    Coercion(
        name="fixed_int_narrowing",
        from_type=is_fixed_int_type,
        to_type=is_fixed_int_type,
        type_match=lambda a, b: (int_traits_of(a) != int_traits_of(b)
                                 and not _is_safe_widening(a, b)),
        narrows_checked=True,
        builds_fresh_value=True,
        codegen=_narrowing_rendered_at_site,
    ),

    # Fixed-width integer to BigInt
    Coercion(
        name="fixed_int_to_bigint",
        from_type=is_fixed_int_type,
        to_type=is_big_int_type,
        widening_safe=True,
        widens_unchecked=True,
        context_free_wrap=True,
        codegen=lambda e, _a, _b, _c: f"::tpy::BigInt({e})",
    ),
    # BigInt to fixed-width integer (narrowing, runtime checked)
    # Sema renders it at the node as the constructor does (the same
    # `to_fixed_check`); the lowering's literal-at-slot conversion reads the
    # row itself.
    Coercion(
        name="bigint_to_fixed_int",
        from_type=is_big_int_type,
        to_type=is_fixed_int_type,
        narrows_checked=True,
        builds_fresh_value=True,
        context_free_wrap=True,
        codegen=lambda e, _a, b, _c: f"({e}).to_fixed_check<{int_payload(b).to_cpp()}>()",
    ),

    # Float coercions
    Coercion(
        name="int_literal_to_float",
        from_type=_is(IntLiteralType),
        to_type=is_float64_type,
        context_free_wrap=True,
        codegen=lambda e, _a, _b, _c: f"static_cast<double>({e})",
    ),
    Coercion(
        name="fixed_int_to_float",
        from_type=is_fixed_int_type,
        to_type=is_float64_type,
        widening_safe=True,
        widens_unchecked=True,
        context_free_wrap=True,
        codegen=lambda e, _a, _b, _c: f"static_cast<double>({e})",
    ),
    Coercion(
        name="bigint_to_float",
        from_type=is_big_int_type,
        to_type=is_float64_type,
        widening_safe=True,
        context_free_wrap=True,
        codegen=lambda e, _a, _b, _c: f"static_cast<double>({e})",
    ),

    # Float literal coercions (adapts to context)
    Coercion(
        name="float_literal_to_float",
        from_type=_is(FloatLiteralType),
        to_type=is_float64_type,
        codegen=lambda e, _a, _b, _c: e,
    ),
    Coercion(
        name="float_literal_to_float32",
        from_type=_is(FloatLiteralType),
        to_type=is_float32_type,
        check_range=float_literal_fits_float,
        # Identity: the literal is retyped at its slot and renders as its
        # double converted.
        codegen=lambda e, _a, _b, _c: e,
    ),

    # float32 coercions (widening to float32)
    Coercion(
        name="int_literal_to_float32",
        from_type=_is(IntLiteralType),
        to_type=is_float32_type,
        context_free_wrap=True,
        codegen=lambda e, _a, _b, _c: f"static_cast<float>({e})",
    ),
    Coercion(
        name="fixed_int_to_float32",
        from_type=is_fixed_int_type,
        to_type=is_float32_type,
        widening_safe=True,
        widens_unchecked=True,
        context_free_wrap=True,
        codegen=lambda e, _a, _b, _c: f"static_cast<float>({e})",
    ),
    Coercion(
        name="bigint_to_float32",
        from_type=is_big_int_type,
        to_type=is_float32_type,
        widening_safe=True,
        context_free_wrap=True,
        # BigInt converts explicitly to `double` only.
        codegen=lambda e, _a, _b, _c: f"static_cast<float>(static_cast<double>({e}))",
    ),
    # float32 -> float (widening, lossless)
    Coercion(
        name="float32_to_float",
        from_type=is_float32_type,
        to_type=is_float64_type,
        widening_safe=True,
        widens_unchecked=True,
        context_free_wrap=True,
        codegen=lambda e, _a, _b, _c: f"static_cast<double>({e})",
    ),
    # No float -> float32 row: float32(x) is spelled. Integers differ: any
    # integer converts into any fixed-width slot, checked at run time where
    # the slot does not hold every value of the source type (the two
    # `narrows_checked` rows above).

    # char -> str at a BORROWING slot. `str`'s param form is a view, so the
    # owning row below would bind the slot to a full-expression temporary and
    # a view the callee hands back would dangle. `char_to_str` views an
    # immortal one-char table, which outlives every caller. Ordered before the
    # owning row so the borrowing sink takes it; `resolve_coercion` skips it
    # wherever the sink owns.
    Coercion(
        name="char_to_borrowed_str",
        from_type=is_char_type,
        to_type=is_str_type,
        # Reads the param-form verdict rather than assuming it: the row only
        # applies while `str`'s borrow form really is a distinct view type.
        type_match=lambda _a, b: has_view_param_form(b),
        borrow_only=True,
        builds_fresh_value=True,
        context_free_wrap=True,
        codegen=lambda e, _a, _b, _c: f"::tpy::char_to_str({e})",
    ),
    # char to str coercion
    Coercion(
        name="char_to_str",
        from_type=is_char_type,
        to_type=is_str_type,
        builds_fresh_value=True,
        context_free_wrap=True,
        codegen=lambda e, _a, _b, _c: f"std::string(::tpy::char_to_str({e}))",
    ),
    # char to String coercion
    Coercion(
        name="char_to_string",
        from_type=is_char_type,
        to_type=is_string_type,
        builds_fresh_value=True,
        context_free_wrap=True,
        codegen=lambda e, _a, _b, _c: f"::tpy::String(1, {e})",
    ),
    # char to StrView coercion
    Coercion(
        name="char_to_strview",
        # `char_to_str` views a static table entry.
        operand=OperandStorage.STATIC,
        from_type=is_char_type,
        to_type=is_str_view_type,
        builds_fresh_value=True,
        context_free_wrap=True,
        codegen=lambda e, _a, _b, _c: f"::tpy::char_to_str({e})",
    ),

    # String <-> str. `String` derives from `std::string`, so String -> str (and
    # -> StrView) is C++-implicit in every position. str -> String materializes
    # at ARG (where `str` renders a view and the `String` slot is
    # `const ::tpy::String&`) and is a C++-implicit copy elsewhere. The ARG wrap
    # skips plain string literals -- `"foo"` is a `const char*`, which the
    # `String` slot converts from directly. Non-literal sources (names, calls,
    # slices) need the wrap.
    Coercion(
        name="string_to_str",
        from_type=is_string_type,
        to_type=is_str_type,
        protocol_safe=True,
    ),
    Coercion(
        name="str_to_string",
        from_type=is_str_type,
        to_type=is_string_type,
        codegen=lambda e, _a, _b, c: (
            e if c != CoercionContext.ARG or (e.startswith('"') and e.endswith('"'))
            else f"::tpy::String({e})"
        ),
    ),

    # String -> StrView (safe implicit, C++ handles std::string -> string_view)
    Coercion(
        name="string_to_strview",
        operand=OperandStorage.READS,
        from_type=is_string_type,
        to_type=is_str_view_type,
        view_of_bare_operand=True,
    ),
    # str -> StrView (safe implicit, C++ handles std::string -> string_view)
    Coercion(
        name="str_to_strview",
        operand=OperandStorage.READS,
        from_type=is_str_type,
        to_type=is_str_view_type,
        view_of_bare_operand=True,
    ),

    # StrView -> String (allocates)
    Coercion(
        name="strview_to_string",
        from_type=is_str_view_type,
        to_type=is_string_type,
        codegen=lambda e, _a, _b, _c: f"::tpy::String({e})",
        protocol_safe=True,
    ),
    # StrView -> str. At ARG position plain `str` params lower to
    # std::string_view, so the transfer is identity; but `Own[str]` params
    # (e.g. list[str].append's value) lower to std::string by value, and
    # INIT/ASSIGN/RETURN targets are also owned std::string -- both need
    # materialization.
    Coercion(
        name="strview_to_str",
        from_type=is_str_view_type,
        to_type=is_str_type,
        codegen=lambda e, _a, b, c: (
            e if c == CoercionContext.ARG and not isinstance(b, OwnType)
            else f"std::string({e})"
        ),
        protocol_safe=True,
    ),
    OPTIONAL_STRVIEW_TO_STR,
    OPTIONAL_STR_TO_STRVIEW,
    OPTIONAL_WIDEN,

    # bytearray -> bytes at a BORROWING `bytes` parameter only: that slot is a
    # span view, which a ByteArray satisfies with no copy. At an owning sink
    # the row does not apply, so the mismatch is reported and the copy has to
    # be written out -- neither buffer type converts to the other and CPython
    # copies at neither, so a silent copy would hand the program a private
    # buffer where CPython shares one. The `bytes` -> `bytearray` direction
    # has no row at all: an immutable buffer cannot back a mutable slot in
    # any position.
    Coercion(
        name="bytearray_to_bytes",
        from_type=is_bytearray_type,
        to_type=is_bytes_type,
        borrow_only=True,
        protocol_safe=True,
    ),

    # bytes/bytearray -> BytesView (safe implicit, vector -> span)
    Coercion(
        name="bytes_to_bytesview",
        operand=OperandStorage.READS,
        from_type=is_bytes_type,
        to_type=is_bytes_view_type,
    ),
    Coercion(
        name="bytearray_to_bytesview",
        operand=OperandStorage.READS,
        from_type=is_bytearray_type,
        to_type=is_bytes_view_type,
    ),

    # BytesView -> bytes/bytearray (allocates)
    Coercion(
        name="bytesview_to_bytes",
        from_type=is_bytes_view_type,
        to_type=is_bytes_type,
        codegen=lambda e, _a, b, _c: f"{view_to_owned_conv(b)}({e})",
        protocol_safe=True,
    ),
    Coercion(
        name="bytesview_to_bytearray",
        from_type=is_bytes_view_type,
        to_type=is_bytearray_type,
        codegen=lambda e, _a, b, _c: f"{view_to_owned_conv(b)}({e})",
        protocol_safe=True,
    ),

    # Pointer coercions
    Coercion(
        name="record_to_ptr",
        operand=OperandStorage.READS,
        from_type=_is_user_record,
        to_type=_is_mutable_ptr,
        type_match=lambda rec, ptr: (
            isinstance(ptr.pointee, NominalType) and ptr.pointee.is_user_record
            and same_base_type(rec, ptr.pointee)
        ),
        requires_lvalue=True,
        requires_mutable_lvalue=True,
        forbid_return_local=True,
        produces_non_null_ptr=True,
        context_free_wrap=True,
        codegen=lambda e, _a, _b, _c: f"&{e}",
    ),
    Coercion(
        name="record_to_const_ptr",
        operand=OperandStorage.READS,
        from_type=_is_user_record,
        to_type=_is_readonly_ptr_match,
        type_match=lambda rec, ptr: (
            isinstance(ptr.inner_pointee, NominalType) and ptr.inner_pointee.is_user_record
            and same_base_type(rec, ptr.inner_pointee)
        ),
        requires_lvalue=True,
        forbid_return_local=True,
        produces_non_null_ptr=True,
        context_free_wrap=True,
        codegen=lambda e, _a, _b, _c: f"&{e}",
    ),
    Coercion(
        name="ptr_to_const_ptr",
        operand=OperandStorage.READS,
        from_type=_is_mutable_ptr,
        to_type=_is_readonly_ptr_match,
        type_match=lambda p1, p2: p1.inner_pointee == p2.inner_pointee,
    ),
    Coercion(
        name="span_to_readonly_span",
        operand=OperandStorage.READS,
        from_type=_is(NominalType),
        to_type=_is(NominalType),
        type_match=lambda s1, s2: (
            is_span(s1) and is_span(s2)
            and not is_readonly_span(s1) and is_readonly_span(s2)
            and unwrap_readonly(s1.type_args[0]) == unwrap_readonly(s2.type_args[0])
        ),
        protocol_safe=True,
    ),
    # basic_slice -> slice (adds step=nullopt). C++ implicit via Slice(BasicSlice) ctor.
    Coercion(
        name="basic_slice_to_slice",
        from_type=is_basic_slice_type,
        to_type=is_slice_type,
    ),
    # Span coercions: any Spannable[T] type can coerce to Span[T]
    # Arg context allows temporaries
    Coercion(
        name="spanlike_to_span_arg",
        operand=OperandStorage.READS,
        from_type=_match_any_side,  # Matches any type; _spanlike_to_span_match filters by protocol
        to_type=_is(NominalType),
        type_match=_spanlike_to_span_match,
        contexts={CoercionContext.ARG},
    ),
    # Non-arg contexts require lvalue (can't take span of temporary)
    Coercion(
        name="spanlike_to_span",
        operand=OperandStorage.READS,
        from_type=_match_any_side,  # Matches any type; _spanlike_to_span_match filters by protocol
        to_type=_is(NominalType),
        type_match=_spanlike_to_span_match,
        contexts={CoercionContext.INIT, CoercionContext.ASSIGN, CoercionContext.RETURN},
        requires_lvalue=True,
        forbid_return_local=True,
    ),
]

# The runtime-checked BigInt -> fixed-width narrowing THIR lowering inserts
# itself at an index it must narrow (`(i).to_fixed_check<int32_t>()`). Sema
# never resolves it, so it stays out of COERCIONS; it is declared here so its
# facts have the same home as every sema rule's.
BIGINT_NARROW = Coercion(
    name="bigint_narrow",
    from_type=is_big_int_type,
    to_type=is_fixed_int_type,
    builds_fresh_value=True,
)


def _proven_value_pair(a: TpyType, b: TpyType) -> bool:
    """A fixed width into a fixed width, a float into a float: the pairs a
    value sema proved is one of a literal's casts between."""
    return ((is_fixed_int_type(a) and is_fixed_int_type(b))
            or (is_float_category(a) and is_float_category(b)))


def _proven_value_fits(lit: TpyType, target: TpyType) -> bool:
    """The licence of `proven_value_cast`: sema's literal type knows the
    value, and the target holds it (a fixed width) or rounds Python's
    binary64 value (a float). An unknown value proves nothing."""
    if not isinstance(lit, (IntLiteralType, FloatLiteralType)) or lit.value is None:
        return False
    return (int_literal_fits_fixed_int(lit, target)
            or float_literal_fits_float(lit, target))


# An overload pin's evaluated literal-typed argument (`3 if c else 3`) cast
# to its variant's parameter, unchecked because sema's literal type proves
# the value fits (`check_range`). Lowering-only.
PROVEN_VALUE_CAST = Coercion(
    name="proven_value_cast",
    from_type=lambda t: is_fixed_int_type(t) or is_float_category(t),
    to_type=lambda t: is_fixed_int_type(t) or is_float_category(t),
    type_match=_proven_value_pair,
    check_range=_proven_value_fits,
    context_free_wrap=True,
    codegen=lambda e, a, b, _c: _literal_value_cast(e, a, b),
)

# An overload pin's argument built into its variant's Optional parameter, so
# C++ binds that variant rather than a plain one (`std::optional<double>(0.1)`).
# Lowering-only; the parameter may be `Own[...]` or `readonly[...]`.
OPTIONAL_ENGAGE = Coercion(
    name="optional_engage",
    from_type=lambda t: not isinstance(repr_shape(t), OptionalType),
    to_type=lambda t: isinstance(repr_shape(t), OptionalType),
)


def coercion_rule(name: str) -> Optional[Coercion]:
    """The declared rule a lowered coercion names, or None for a tag no rule
    declares."""
    return _RULES_BY_NAME.get(name)


STRING_TO_STR_COERCION = "string_to_str"

# Str-family coercions that are identity in EVERY position (no codegen lambda):
# both sides of string_to_str spell std::string (`String` derives from it); the
# view-target arms (`view_of_bare_operand`) feed a std::string_view slot every
# source converts into implicitly.
IDENTITY_STR_COERCIONS = (frozenset({STRING_TO_STR_COERCION})
                          | frozenset(rule.name for rule in COERCIONS
                                      if rule.view_of_bare_operand))


def peel_identity_coercions(expr: TpyExpr,
                            stop: TpyExpr | None = None) -> TpyExpr:
    """`expr` under its identity str-family coercions
    (`IDENTITY_STR_COERCIONS`), stopping at `stop`: the value every position
    renders bare."""
    while (expr is not stop and isinstance(expr, TpyCoerce)
           and expr.coercion.name in IDENTITY_STR_COERCIONS):
        expr = expr.expr
    return expr


def resolve_coercion(actual: TpyType, expected: TpyType,
                     ctx: Optional[CoercionContext],
                     sink_owns: bool = False) -> Optional[Coercion]:
    """Find a coercion rule that converts actual to expected in the given context.

    `ctx` is None when the caller knows of no context. A row that names the
    contexts it applies in is a positive admission, so it does not apply under
    an unknown one.

    `sink_owns` is the caller's verdict that the destination owns what it is
    handed rather than borrowing it; a `borrow_only` row is not admitted there.
    """
    # PERF TODO: linear scan over ~39 rules, each evaluating two Python-level
    # predicates (from_type / to_type) plus an optional type_match. When primitive
    # subclasses were collapsed to NominalType singletons, from_type / to_type
    # changed from C-level isinstance checks to Python calls that do a
    # type_def_of dict lookup. Most rules are indexable by (from_qname, to_qname) --
    # a hash-table dispatch with a fallback linear scan for wildcard-side rules
    # (spanlike_to_span_arg, DEREF_COERCION) would cut per-call cost >10x.
    # Not worth doing until a profile shows dispatch in the top costs.
    # A `Literal` target holds only its values, which its base's rows
    # would not check.
    if isinstance(expected, LiteralType) and not expected.admits(actual):
        return None
    for coercion in COERCIONS:
        if coercion.contexts is not None and ctx not in coercion.contexts:
            continue
        if coercion.borrow_only and sink_owns:
            continue
        if coercion.from_type(actual) and coercion.to_type(expected):
            if coercion.type_match(actual, expected):
                return coercion
    return None


def coercion_refuses_value(actual: TpyType, expected: TpyType,
                           ctx: Optional[CoercionContext]) -> bool:
    """Whether the row converting `actual` to `expected` refuses this
    value: its `check_range` fails (an int literal a fixed width cannot
    hold, a float literal float32 cannot). False when no row applies."""
    row = resolve_coercion(actual, expected, ctx)
    return (row is not None and row.check_range is not None
            and not row.check_range(actual, expected))


def context_free_wrap_template(coercion: Coercion, actual: TpyType,
                               expected: TpyType) -> Optional[str]:
    """The `{0}` render template of a `context_free_wrap` row, else None.

    The template is the row's OWN codegen lambda applied to the placeholder,
    so a coercion's C++ spelling has one home; a second table of the same
    renders drifts (`char_to_string` shipped `std::string(1, c)` from one and
    `::tpy::String(1, c)` from the other). The context handed to the lambda is
    arbitrary -- that is exactly what the flag asserts.
    """
    if not coercion.context_free_wrap:
        return None
    return coercion.codegen("{0}", actual, expected, CoercionContext.ARG)


def borrow_only_veto(actual: TpyType, expected: TpyType,
                     ctx: Optional[CoercionContext],
                     sink_owns: bool) -> Optional[Coercion]:
    """The row that converts this pair, but only where the destination borrows,
    asked at a destination that OWNS.

    Not-None means the value can be handed over at a borrowing position and
    this position is not one, so what the program is missing is the copy.
    `resolve_coercion` refuses the same row; this reports WHY, so the mismatch
    can say what to write.
    """
    if not sink_owns:
        return None
    for coercion in COERCIONS:
        if not coercion.borrow_only:
            continue
        if coercion.contexts is not None and ctx not in coercion.contexts:
            continue
        if coercion.from_type(actual) and coercion.to_type(expected):
            if coercion.type_match(actual, expected):
                return coercion
    return None


def is_protocol_safe_coercion(actual: TpyType, expected: TpyType) -> bool:
    """Check if actual can coerce to expected in a protocol return type context.

    Only lossless coercions marked protocol_safe=True are considered.
    """
    for coercion in COERCIONS:
        if not coercion.protocol_safe:
            continue
        if coercion.from_type(actual) and coercion.to_type(expected):
            if coercion.type_match(actual, expected):
                return True
    return False


def is_protocol_type_arg_widening(
    actual: TpyType, expected: TpyType, default_int_type: TpyType,
) -> bool:
    """Check if actual->expected is a lossless widening at a protocol type-arg position.

    Used for container conformance (e.g. list[A] satisfies Iterable[B]) where
    the caller iterates actual and each element implicitly widens into expected.
    Narrowing is rejected (list[int32] must NOT satisfy Iterable[uint8]).

    At this position `actual` is an element type of a container, never a scalar.
    IntLiteralType's concrete value is therefore meaningless (it describes the
    first element only, not the whole sequence), so we treat it as the compiler's
    default int type and fall through to the standard int->int widening rules.
    """
    # readonly is a container-level qualifier at element positions.
    actual = unwrap_readonly(actual)
    expected = unwrap_readonly(expected)
    if isinstance(actual, IntLiteralType):
        actual = default_int_type
    elif isinstance(actual, FloatLiteralType):
        # No default_float concept: any float target is a lossless widening
        # of an abstract float literal.
        return is_float64_type(expected) or is_float32_type(expected)
    if actual == expected:
        return True
    return _safe_widening_row(actual, expected) is not None


def _safe_widening_row(actual: TpyType, expected: TpyType) -> Coercion | None:
    return next((c for c in COERCIONS
                 if c.widening_safe and c.from_type(actual)
                 and c.to_type(expected) and c.type_match(actual, expected)),
                None)


def widens_without_check(actual: TpyType, expected: TpyType) -> bool:
    """Whether a value of `actual` converts into `expected` by a numeric
    widening C++ makes implicitly and that cannot raise (a
    `widens_unchecked` row)."""
    row = _safe_widening_row(actual, expected)
    return row is not None and row.widens_unchecked


def _widens_in_family(actual: TpyType, expected: TpyType) -> bool:
    """Whether `actual` widens into `expected` without a check
    (`widens_without_check`) and stays an integer or a float."""
    return (widens_without_check(actual, expected)
            and is_float_category(actual) == is_float_category(expected))


# Whether C++ converts a reference to the first type into one to the
# second with no adapter: the second is a class the first inherits, or a
# @dynamic protocol its emitted struct derives from.
Inherits = Callable[[TpyType, TpyType], bool]


class CallableMisfit(NamedTuple):
    """The first position at which a callable does not fit a callback slot:
    `index` is the parameter's index, None for the return; `actual` is the
    callable's type there, `expected` the slot's. `borrowed`: the return
    is handed out as a reference where the slot holds its own value;
    `fresh`: the return is handed out by value where the slot hands back
    a borrow; `lends_state`: an `Fn` value, which may hand back a borrow
    of its own state, at a `Callable` slot whose borrow must point into
    its arguments."""
    index: int | None
    actual: TpyType
    expected: TpyType
    borrowed: bool = False
    fresh: bool = False
    lends_state: bool = False


class CallableUpcast(NamedTuple):
    """A parameter position a callable fit accepted because C++ inherits:
    the slot hands `passed`, a subclass, to the callable's `param`, the
    class it derives from (both with readonly / Own set aside)."""
    index: int
    passed: NominalType
    param: NominalType


class CallableFit(NamedTuple):
    """A callable fit's verdict (`callable_fit`): the first misfit, None
    when it fits, and the parameter positions it accepted by inheritance."""
    misfit: CallableMisfit | None
    upcasts: tuple[CallableUpcast, ...] = ()


def _logical(t: TpyType) -> TpyType:
    t = unwrap_ref_type(t)
    return t.family.owned_type if isinstance(t, PendingViewType) else t


def _view_family(t: TpyType) -> ViewTypeFamily | None:
    """The view family whose owned type or view `t` is; None for the
    mutable sibling (`String`), whose parameter form is its own."""
    family = view_family_of(t)
    if family is None or t not in (family.owned_type, family.view_type):
        return None
    return family


def _union_members(t: TpyType) -> tuple[TpyType, ...] | None:
    if isinstance(t, OptionalType):
        inner = t.inner
        return inner.members if isinstance(inner, UnionType) else (inner,)
    return t.members if isinstance(t, UnionType) else None


def _by_value(t: TpyType) -> bool:
    """Whether every C++ form of `t` is the value itself: no `Own`, and
    nothing inside that is a borrowing view or a reference type -- a tuple
    of a class passes as a tuple of pointers but is held as one of
    objects."""
    t = unwrap_readonly(unwrap_ref_type(t))
    return not isinstance(t, OwnType) and _holds_values(t)


def _holds_values(t: TpyType) -> bool:
    """Whether `t` holds no borrowing view and no reference type. A
    `Callable` holds its target by value whatever its signature names."""
    t = unwrap_readonly(unwrap_ref_type(t))
    if isinstance(t, CallableType):
        return True
    members = _union_members(t)
    if members is not None:
        return all(_holds_values(m) for m in members)
    return not (holds_borrowing_view(t)
                or contains_reference_type(t, held_only=True))


def _is_number(t: TpyType) -> bool:
    return (is_fixed_int_type(t) or is_big_int_type(t)
            or is_float64_type(t) or is_float32_type(t))


def _tuple_received(param: TupleType, passed: TupleType) -> bool:
    """Whether a tuple parameter receives a different tuple: each element
    the same or a numeric widening, and both tuples numbers only, so the
    converted copy is a numeric conversion per element, as a scalar
    parameter's is."""
    pairs = list(zip(param.element_types, passed.element_types))
    return (len(param.element_types) == len(passed.element_types)
            and all(_is_number(p) and _is_number(s)
                    and (p == s or widens_without_check(s, p))
                    for p, s in pairs))


def _held_by_value(held: TpyType, value: TpyType) -> bool:
    """Whether a position C++ holds by value (a `Callable` slot's return, a
    union member) of type `held` takes a `value` unchanged: an equal type,
    a numeric widening, and a by-value `value` (`_by_value`) into a by-value
    Optional whose payload takes it or a by-value union it is a member of."""
    if held == value or widens_without_check(value, held):
        return True
    if not (_by_value(value) and _by_value(held)):
        return False
    if isinstance(held, OptionalType):
        return _held_by_value(held.inner, value)
    return isinstance(held, UnionType) and value in held.members


def _param_receives(param: TpyType, passed: TpyType, inherits: Inherits,
                    upcast: list[tuple[NominalType, NominalType]] | None = None,
                    ) -> bool:
    """Whether a callable's parameter of type `param`, a reference or a view
    in C++, binds what a slot passing `passed` hands it. A subclass bound
    to its base is recorded as (`passed`, `param`) in `upcast`."""
    if param == passed:
        return True
    if isinstance(param, ReadonlyType):
        return _param_receives(param.wrapped, unwrap_readonly(passed), inherits,
                               upcast)
    if isinstance(passed, (ReadonlyType, OwnType)):
        return False
    if isinstance(param, OwnType):
        # An owned by-value type whose parameter is no view takes what its
        # parameter takes; `Own[str]` is a `std::string` where `str` is a
        # view.
        owned = _logical(param.wrapped)
        return (_by_value(owned) and not has_view_param_form(owned)
                and _param_receives(owned, passed, inherits, upcast))
    if widens_without_check(passed, param):
        return True
    if (isinstance(param, NominalType) and isinstance(passed, NominalType)
            and inherits(passed, param)):
        if upcast is not None:
            upcast.append((passed, param))
        return True
    family = _view_family(param)
    if family is not None:
        # The owned type and the view share one parameter form; the owned
        # type's parameter also binds its mutable sibling (`String`).
        return (_view_family(passed) is family
                or (param == family.owned_type
                    and family.promote_param_match(passed)))
    if isinstance(param, TupleType) and isinstance(passed, TupleType):
        return _tuple_received(param, passed)
    if _union_members(param) is None:
        return False
    # Only a by-value union holds its members by value, and only a value
    # whose own parameter form is that value converts into it. A str /
    # bytes value is a view there, which `str | None`'s parameter form
    # keeps as one.
    if has_view_param_form(passed):
        return isinstance(param, OptionalType) and param.inner == passed
    return _held_by_value(param, passed)


def _param_fits(passed: TpyType, param: TpyType, exact: bool,
                inherits: Inherits, wildcards: AbstractSet[str],
                upcast: list[tuple[NominalType, NominalType]]) -> bool:
    passed, param = _logical(passed), _logical(param)
    if contains_type_param(passed, set(wildcards)) or passed == param:
        return True
    # A by-value type's owned form is passed as the value itself, which
    # its parameter form binds.
    if (isinstance(passed, OwnType) and _by_value(passed.wrapped)
            and _logical(passed.wrapped) == param):
        return True
    return not exact and _param_receives(param, passed, inherits, upcast)


def _return_form(t: TpyType) -> TpyType:
    """`t` as its storage form tells it: `Own[T]` is `T` where it holds `T`
    by value, and keeps its own form where it holds a pointer (a @dynamic
    protocol)."""
    t = _logical(t)
    if isinstance(t, OwnType) and t.wrapped in t.held_by_value():
        return _logical(t.wrapped)
    return t


def _return_fits(returned: TpyType, slot_return: TpyType, exact: bool,
                 wildcards: AbstractSet[str]) -> bool:
    # An owning slot takes its own value: a readonly borrow of it differs
    # in form alone, which the form check names (`borrowed`).
    owning = isinstance(_logical(slot_return), OwnType)
    slot_return, returned = _return_form(slot_return), _return_form(returned)
    if contains_type_param(slot_return, set(wildcards)) or slot_return == returned:
        return True
    if owning and unwrap_readonly(returned) == slot_return:
        return True
    return not exact and _held_by_value(slot_return, returned)


def owning_param(param: TpyType) -> bool:
    """Whether a callable's parameter of type `param` takes over the value
    it receives (`Own[X]`), which only a call handing over each value it
    passes can feed."""
    return isinstance(_logical(param), OwnType)


def callable_misfit(
    actual: CallableType, expected: CallableType,
    *, inherits: Inherits, exact: bool = False,
    wildcards: AbstractSet[str] = frozenset(),
    owning: AbstractSet[int] = frozenset(),
) -> CallableMisfit | None:
    """The first position at which a callable of type `actual` cannot stand
    at the callback slot `expected`, None when it fits (`callable_fit`)."""
    return callable_fit(actual, expected, inherits=inherits, exact=exact,
                        wildcards=wildcards, owning=owning).misfit


def callable_fit(
    actual: CallableType, expected: CallableType,
    *, inherits: Inherits, exact: bool = False,
    wildcards: AbstractSet[str] = frozenset(),
    owning: AbstractSet[int] = frozenset(),
) -> CallableFit:
    """The first position at which a callable of type `actual` cannot stand
    at the callback slot `expected`, None when it fits. `actual` must have
    the slot's arity. A named function or callable object is described by
    its own signature as an `Fn` (`make_fn_type`): like a template
    parameter's callable, its return is its own form; a `Callable` value is
    a std::function, whose return reads as a def's (`contract_return`).

    A call through the slot renders no TPy conversion: each value it passes
    must be received unchanged by the callable's parameter, and the
    callable's return by the slot's return, as C++ receives it there. A
    parameter (a reference or a view) receives an equal type (`Ref` set
    aside), `T` into `readonly[T]`, a numeric widening
    (`widens_without_check`), a subclass C++ inherits (`inherits`), a str /
    bytes owned type or view into either (and the owned type's mutable
    sibling into it), a tuple of numbers element by element as equal or
    widened when both tuples hold numbers only (`_tuple_received`), and a
    by-value union or Optional as a by-value position takes it (a str /
    bytes value only into an Optional). A by-value position -- a
    `Callable` slot's return, a union member -- receives an equal type, a
    numeric widening, and a by-value type (`_by_value`: not `Own`, no
    reference or view inside, a `Callable` whatever its signature) into a
    by-value Optional whose payload receives it or a by-value union it is
    a member of (`_held_by_value`). Both returns read as a def's: a slot
    whose return is a borrow (a bare reference type) takes only a callable
    whose return is one, and a slot holding its own result (an `Own`
    return, a std::function's result of another form) only a return the
    callable hands out by value (`returns_storage_form`), never a
    reference or a borrow pointer -- unless the slot's DECLARED return is
    an open type parameter (`CallableType.returns_open`), which each
    instantiation's convention answers. An `Fn` slot's return
    is the callable's own, so it must be equal. `Own` on a return counts as a type only
    where it changes the storage form (a @dynamic protocol), and on a
    parameter's value only for a by-value type; an `Own[X]` parameter
    whose `X` is by-value and whose parameter form is no view is `X`'s
    parameter. A void slot return takes any return. With `exact` only
    equal positions fit. A slot position naming one of `wildcards` -- the type
    parameters the call at hand is inferring -- fits anything. At a position
    in `owning` the call hands over each value it passes there, so an
    `Own[X]` parameter receives it as `Own[X]`. The fit also lists each
    parameter that receives a subclass of its class (`CallableUpcast`).
    """
    ret = actual.return_type
    upcasts: list[CallableUpcast] = []
    for i, (passed, param) in enumerate(zip(expected.param_types,
                                            actual.param_types)):
        if i in owning and owning_param(param):
            passed = OwnType(_logical(passed))
        upcast: list[tuple[NominalType, NominalType]] = []
        if not _param_fits(passed, param, exact, inherits, wildcards, upcast):
            return CallableFit(CallableMisfit(i, param, passed))
        upcasts.extend(CallableUpcast(i, sub, base) for sub, base in upcast)
    fits = CallableFit(None, tuple(upcasts))
    slot_return = expected.return_type
    if isinstance(slot_return, VoidType):
        return fits
    # An Fn slot is a template parameter: a call through it has the
    # callable's own return type, so only a std::function converts one.
    if not _return_fits(ret, slot_return,
                        exact or expected.is_template, wildcards):
        return CallableFit(CallableMisfit(None, ret, slot_return))
    # An open return is answered by what the call binds it to (`P` a
    # borrow, `Own[P]` a fresh value), a form it cannot hand back refused at
    # the instantiation (`own_copy.OptSlotRule.BARE_RESULT` /
    # `CALLABLE_FORM`); an `Own[T]` slot still owns its result, so a
    # borrowed reference does not fit it -- a value type, returned by
    # value, does.
    if (contains_type_param(_return_form(slot_return), set(wildcards))
            and not isinstance(_logical(slot_return), OwnType)):
        return fits
    # Both forms are the def twins' (`CallableType.result_form`): a slot
    # that hands back a borrow takes only a callable that does, and one
    # that hands back its own value only one that hands it out by value;
    # either other pairing would copy where the caller sees the original,
    # or fail the C++ build.
    if result_lends(expected.return_type):
        if actual.hands_storage():
            return CallableFit(CallableMisfit(None, ret, slot_return,
                                              fresh=True))
        return fits
    if ((expected.hands_storage()
            or isinstance(_logical(slot_return), OwnType))
            and not actual.hands_storage()):
        return CallableFit(CallableMisfit(None, ret, slot_return,
                                          borrowed=True))
    return fits


def callable_fits(
    actual: CallableType, expected: CallableType,
    *, inherits: Inherits, exact: bool = False,
    wildcards: AbstractSet[str] = frozenset(),
    owning: AbstractSet[int] = frozenset(),
) -> bool:
    """Whether a callable of type `actual` fits the callback slot
    `expected` (`callable_misfit`)."""
    return (len(actual.param_types) == len(expected.param_types)
            and callable_misfit(actual, expected, inherits=inherits,
                                exact=exact, wildcards=wildcards,
                                owning=owning) is None)


def callable_value_fits(
    actual: CallableType, expected: CallableType, *, inherits: Inherits,
    wildcards: AbstractSet[str] = frozenset(),
) -> bool:
    """Whether a callable VALUE of type `actual` fits the slot `expected`
    (`callable_value_fit`)."""
    fit = callable_value_fit(actual, expected, inherits=inherits,
                             wildcards=wildcards)
    return fit is not None and fit.misfit is None


def callable_value_fit(
    actual: CallableType, expected: CallableType, *, inherits: Inherits,
    wildcards: AbstractSet[str] = frozenset(),
) -> CallableFit | None:
    """The fit of a callable VALUE of type `actual` at the slot `expected`
    (`callable_fit`), None when the arities differ or an erased void slot
    meets a callable that returns a value. A std::function converted into
    another of a different signature builds a new wrapper, so between two
    erased callables only an unchanged signature fits -- a void slot
    return included."""
    if len(actual.param_types) != len(expected.param_types):
        return None
    erased = not (actual.is_template or expected.is_template)
    if (erased and isinstance(expected.return_type, VoidType)
            and not isinstance(actual.return_type, VoidType)):
        return None
    fit = callable_fit(actual, expected, inherits=inherits, exact=erased,
                       wildcards=wildcards)
    # An `Fn` value is any callable, one handing back its own state
    # included; a `Callable`'s borrow (an open one's, at a reference
    # instantiation) points into its arguments only.
    if (fit.misfit is None and actual.is_template
            and not expected.is_template
            and result_lends(expected.return_type)
            and not contains_type_param(expected.return_type,
                                        set(wildcards))):
        return CallableFit(CallableMisfit(None, actual.return_type,
                                          expected.return_type,
                                          lends_state=True))
    return fit


def _deref_codegen(e: str, actual: TpyType, _expected: TpyType, _ctx: CoercionContext) -> str:
    if isinstance(actual, PtrType):
        return f"::tpy::deref_check({e})"
    return f"{e}.__deref__()"


DEREF_COERCION = Coercion(
    name="deref_to_target",
    operand=OperandStorage.READS,
    from_type=_match_any_side,
    to_type=_match_any_side,
    codegen=_deref_codegen,
)

# @value_ptr_coercion: T -> Ptr[T] coercion for any type (not in COERCIONS list).
# Applied explicitly by calls.py for functions with @value_ptr_coercion.
VALUE_TO_PTR = Coercion(
    name="value_to_ptr",
    operand=OperandStorage.READS,
    from_type=_match_any_side,
    to_type=_is(PtrType),
    requires_lvalue=True,
    requires_mutable_lvalue=True,
    forbid_return_local=True,
    produces_non_null_ptr=True,
    context_free_wrap=True,
    codegen=lambda e, _a, _b, _c: f"&{e}",
)

# Pre-built coercions for inheritance-based upcasts (not in COERCIONS list --
# requires TypeRegistry access that type_match lambdas don't have).
# Used directly by compatibility.py.
UPCAST_TO_PTR = Coercion(
    name="upcast_to_ptr",
    operand=OperandStorage.READS,
    from_type=_is(NominalType),
    to_type=_is(PtrType),
    requires_lvalue=True,
    requires_mutable_lvalue=True,
    forbid_return_local=True,
    produces_non_null_ptr=True,
    context_free_wrap=True,
    codegen=lambda e, _a, _b, _c: f"&{e}",
)

# Pre-built coercions for __span__() and Spannable[T] protocol coercion to ReadOnlySpan.
# Used directly by compatibility.py (not in COERCIONS list); from_type is not consulted.
# Codegen is handled in expressions.py _gen_span_coercion.
# Arg context: temporaries allowed.
SPAN_METHOD_TO_SPAN_ARG = Coercion(
    name="span_method_to_span_arg",
    operand=OperandStorage.READS,
    from_type=_match_any_side,
    to_type=_is(NominalType),
)

# Non-arg contexts: lvalue required, no returning locals.
SPAN_METHOD_TO_SPAN = Coercion(
    name="span_method_to_span",
    operand=OperandStorage.READS,
    from_type=_match_any_side,
    to_type=_is(NominalType),
    requires_lvalue=True,
    forbid_return_local=True,
)

UPCAST_TO_CONST_PTR = Coercion(
    name="upcast_to_const_ptr",
    operand=OperandStorage.READS,
    from_type=_is(NominalType),
    to_type=_is(PtrType),
    requires_lvalue=True,
    forbid_return_local=True,
    produces_non_null_ptr=True,
    context_free_wrap=True,
    codegen=lambda e, _a, _b, _c: f"&{e}",
)


def any_stored_type(actual: TpyType) -> 'TpyType | None':
    """The number type a number typed `actual` is stored at inside a
    tpy::Any: a literal's canonical one, a fixed-width int's or a float's
    own; None for any other source, whose rendered expression decides."""
    if isinstance(actual, IntLiteralType):
        # TPy's `int` annotation is BigInt; storing IntLiteral sources as
        # BigInt makes `cast(int, x)` work for the natural pattern
        # `x: Any = 42; cast(int, x)`.
        return BIGINT
    if isinstance(actual, FloatLiteralType):
        return FLOAT
    if is_fixed_int_type(actual) or is_float_category(actual):
        return actual
    return None


# T -> Any: type-erased storage. View types are converted to their owning
# equivalent at the storage site so the Any cell owns its contents (the
# typeid stored in std::any is the owning type, not the view type). All
# other copyable types are stored as-is. Sema (compatibility.py) gates
# move-only sources before this coercion is reached.
def _any_storage_form(
    e: str, actual: TpyType, c: CoercionContext,
) -> str:
    """Return the C++ expression to pass to `::tpy::make_any(...)` for
    storing `e` (statically typed `actual`) inside a tpy::Any.

    The expression must produce a value whose decayed C++ type is the
    intended storage typeid -- argument deduction in `make_any<T>(value)`
    picks T from this expression, so the typeid is spelled from the
    resolved TPy type wherever the rendered expression could deduce
    differently, never trusted to deduction:

    - Literal-typed sources (IntLiteralType / FloatLiteralType /
      LiteralType) resolve to their canonical storage type so the typeid
      is stable regardless of which literal value triggered the coercion
      (`x: Any = 42` and `[42]: list[Any]` both store BigInt).

    - Scalars (fixed-width ints, floats, bool, char) are spelled with
      their C++ type: a fixed-int constructor over a literal folds to the
      bare literal (`int64(1)` renders `1`), which deduces `int`.

    - str / bytes sources store the family's OWNED form whatever position
      they come from: a literal (`const char*`), a view (a param, or a
      LOCAL whose storage sema left pending), or an owned value (where
      the construction is a copy; correctness over micro-efficiency).

    - Container literals reach codegen as raw brace-init expressions
      (`{1, 2, 3}`); make_any's argument deduction can't pick a type
      from a braced-init, so we prefix with the explicit C++ container
      type. For non-literal sources the same prefix is just a copy ctor.

    The bare tail below -- records, `Span` and `Array` -- is the UN-SPELLED
    remainder: it stores whatever C++ value the expression produced. That is
    right for the two owning members and wrong for `Span`, whose view is
    copied into a cell that outlives the buffer
    (`BUGS.md#span-into-any-stores-view`).
    """
    stored = any_stored_type(actual)
    if isinstance(actual, FloatLiteralType):
        return f"static_cast<{stored.to_cpp()}>({e})"
    if stored is not None:
        return f"{stored.to_cpp()}({e})"
    if is_bool_type(actual) or is_char_type(actual):
        return f"{actual.to_cpp()}({e})"
    if is_bytearray_type(actual):
        # A reference type with its own storage form, not the family's.
        if c == CoercionContext.ARG:
            return f"{view_to_owned_conv(actual)}({e})"
        return e
    fam = next((f for f in VIEW_TYPE_FAMILIES if f.is_any_member(actual)), None)
    if fam is not None:
        return f"{view_to_owned_conv(fam.owned_type)}({e})"
    if is_list(actual) or is_dict(actual) or is_set(actual):
        cpp = actual.to_cpp()
        return f"{cpp}{e}" if e.startswith("{") else f"{cpp}({e})"
    return e


def wrap_into_any(
    e: str, actual: TpyType,
    ctx: CoercionContext = CoercionContext.INIT, *,
    truth: bool = False, index: bool = False,
) -> str:
    """Build the C++ expression that wraps `e` (typed `actual`) as a tpy::Any.
    Shared by the INTO_ANY coercion and by container-element codegen sites
    where the element slot type is Any (list[Any], dict[K, Any], ...).
    `e` is the `{0}` placeholder of a `str.format` template. `truth`: the
    payload's truth test (the call its class's test makes) goes to the
    cell's truth slot at the next placeholder; `index`: its class's
    `__index__` call, to its integer read, at the one after.
    """
    stored = _any_storage_form(e, actual, ctx)
    if not truth and not index:
        return f"::tpy::make_any({stored})"
    slots = ["{1}" if truth else "::tpy::truth_default"]
    if index:
        slots.append("{2}" if truth else "{1}")
    return f"::tpy::make_any({stored}, {', '.join(slots)})"


def _into_any_codegen(
    e: str, actual: TpyType, _expected: TpyType, c: CoercionContext,
) -> str:
    return wrap_into_any(e, actual, c)


INTO_ANY = Coercion(
    name="into_any",
    operand=OperandStorage.COPIES,
    from_type=_match_any_side,
    to_type=_is(AnyType),
    codegen=_into_any_codegen,
)


# T -> Own[@dynamic P]: the erasure into `std::unique_ptr<P>`, decided per
# source by `sema/dyn_erasure.py`, one coercion per verdict -- a record
# that C++-inherits P is `std::make_unique<T>(x)`, a structural conformer
# the owning `make_adapter<Base>(x)` Adapter, an async-def factory call the
# Adapter over the coroutine frame the call builds. Each spells a C++ type
# from the program's own declarations, so the lowering renders it; each
# builds a fresh owner.
INTO_DYN_INHERIT = Coercion(
    name="into_dyn_inherit",
    from_type=_match_any_side,
    to_type=_is(OwnType),
    builds_fresh_value=True,
)
INTO_DYN_ADAPTER = Coercion(
    name="into_dyn_adapter",
    from_type=_match_any_side,
    to_type=_is(OwnType),
    builds_fresh_value=True,
)
INTO_DYN_FACTORY = Coercion(
    name="into_dyn_factory",
    from_type=_match_any_side,
    to_type=_is(OwnType),
    builds_fresh_value=True,
)
# ... and a bound coroutine handle (its optional slot) moved into the
# Adapter, which takes the frame the handle holds.
INTO_DYN_HANDLE = Coercion(
    name="into_dyn_handle",
    from_type=_match_any_side,
    to_type=_is(OwnType),
    builds_fresh_value=True,
)
DYN_ERASURES = (INTO_DYN_INHERIT, INTO_DYN_ADAPTER, INTO_DYN_FACTORY,
                INTO_DYN_HANDLE)


# Any -> T auto-coerce: runtime checked extraction. Target T must be a
# concrete type (sema gates Union / Optional / generic-type-param targets
# before reaching this codegen). When the typeid mismatches at runtime,
# any_cast_or_panic delivers the documented panic message.
FROM_ANY = Coercion(
    name="from_any",
    operand=OperandStorage.COPIES,
    from_type=_is(AnyType),
    to_type=_match_any_side,
    codegen=lambda e, _a, b, _c: f"::tpy::any_cast_or_panic<{b.to_cpp()}>({e})",
)


_RULES_BY_NAME = {rule.name: rule for rule in (
    *COERCIONS, BIGINT_NARROW, PROVEN_VALUE_CAST, OPTIONAL_ENGAGE, *DYN_ERASURES,
    DEREF_COERCION, FROM_ANY)}
