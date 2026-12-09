"""Shared helpers for extracting literal values from AST expression nodes.

Handles bare `str` / `int` / `bool` literals plus the unary-minus form
`-<int_literal>` (CPython encodes `-1` as `TpyUnaryOp("-", TpyIntLiteral(1))`),
and peels a single `TpyCoerce` wrapper so callers don't have to.
"""
from typing import TYPE_CHECKING, Callable

from ..modules.registry import get_builtin_type_obj
from ..parse import (
    TpyBinOp, TpyBytesLiteral, TpyCall, TpyExpr, TpyFieldAccess, TpyFloatLiteral,
    TpyMethodCall, TpyName, TpyNoneLiteral, TpyStrLiteral, TpyIntLiteral,
    TpyBoolLiteral, TpyUnaryOp, TpyCoerce, const_tuple_index,
)
from ..diagnostics import SemanticError
from ..parse.nodes import op_spelling
from ..type_def_registry import (
    float_traits_of, int_traits_of, is_big_int_type, is_bool_type,
    is_char_type, is_fixed_int_type, is_str_type,
)
from ..prescan import literal_constant
from ..typesys import (
    BOOL, BYTES, FLOAT, INT32, NO_VALUE, FunctionInfo, holds_literal, FloatLiteralType, IntLiteralType,
    LiteralType,
    LiteralValue, LiteralTag, NONE, NominalType, OwnType, STR, TpyType,
    contains_hole, is_any_str_type, is_integer_type, is_numeric_type,
    unwrap_readonly, unwrap_ref_type,
)
from ..value_category import peel_coerce
from .read_binding import ReadKind, resolve_read

if TYPE_CHECKING:
    from collections.abc import Iterable
    from .context import SemanticContext


def numeric_literal_type(t: TpyType | None) -> IntLiteralType | FloatLiteralType | None:
    """`t` as a numeric literal's type -- what sema gives a literal, a
    constant folded over literals, or an expression that keeps a literal's
    type (a walrus, a conditional with equal branches) -- else None. The
    one test of a literal operand, so the ranking and the literal pin agree
    on which operands are literals."""
    if t is None:
        return None
    t = unwrap_ref_type(t)
    if isinstance(t, OwnType):
        t = t.wrapped
    return t if isinstance(t, (IntLiteralType, FloatLiteralType)) else None


def literal_member(lit: LiteralType,
                   members: 'tuple[TpyType, ...]') -> TpyType | None:
    """The one of `members` (an `@overload` implementation parameter's
    types) a `Literal` stub at that parameter narrows: its base, or for an
    integer Literal any integer type, whose width the stub then takes."""
    for member in members:
        base = member.base_type if isinstance(member, LiteralType) else member
        if base == lit.base_type or (lit.is_int_base()
                                     and is_integer_type(base)):
            return base
    return None


def _value_fits_base(v: LiteralValue, lit: LiteralType) -> bool:
    """Whether a literal value is of the kind `lit`'s set holds."""
    if v.tag is LiteralTag.STR:
        return lit.is_str_base()
    if v.tag is LiteralTag.BOOL:
        return lit.is_bool_base()
    return v.tag is LiteralTag.INT and lit.is_int_base()


def source_values(ctx: 'SemanticContext', source_expr: TpyExpr | None,
                  ) -> tuple[LiteralValue, ...] | None:
    """The values a source expression is proven to hold: a literal's own,
    or every literal a local of this body is ever bound to (a local some
    binding of which stores no literal proves none)."""
    if source_expr is None:
        return None
    lv = literal_value_from_expr(source_expr)
    if lv is not None:
        return (lv,)
    name = peel_coerce(source_expr)
    if not isinstance(name, TpyName):
        return None
    values = ctx.func.literal_locals.bound_values(name.name)
    if values is None or resolve_read(ctx, name.name).kind is not ReadKind.LOCAL:
        # A comprehension's or a lambda's own binding of the name, or a
        # capture, is another variable.
        return None
    return values


def literal_admits(ctx: 'SemanticContext', expected: LiteralType,
                   actual: TpyType, source_expr: TpyExpr | None,
                   ) -> TpyType | LiteralValue | None:
    """Whether a `Literal` slot admits this value: the type to check it as
    (`actual` when the type proves it, else the `Literal` of the values
    its source is proven to hold), or the first proven value outside the
    set, or None when nothing proves the value is in it."""
    if expected.admits(actual):
        return actual
    values = source_values(ctx, source_expr)
    if values is None or not all(_value_fits_base(v, expected)
                                 for v in values):
        return None
    for v in values:
        if v not in expected.values:
            return v
    return proven_literal(values, actual, expected.base_type)


_KIND_DEFAULT = {LiteralTag.STR: STR, LiteralTag.BOOL: BOOL,
                 LiteralTag.INT: INT32}


def proven_literal(values: tuple[LiteralValue, ...], actual: TpyType,
                   fallback: TpyType | None = None) -> LiteralType | None:
    """The `Literal` of the values a value of type `actual` is proven to
    hold, all of one kind: its base is the value's own concrete type of that
    kind (an `int32` local into an `int` set converts), else `fallback`,
    else the kind's default. None for values of mixed or no kind."""
    tags = {v.tag for v in values}
    tag = tags.pop() if len(tags) == 1 else None
    if tag not in _KIND_DEFAULT:
        return None
    of_kind = {LiteralTag.STR: is_str_type, LiteralTag.BOOL: is_bool_type,
               LiteralTag.INT: is_integer_type}[tag]
    bare = unwrap_readonly(unwrap_ref_type(actual))
    base = (bare if isinstance(bare, NominalType) and of_kind(bare)
            else fallback or _KIND_DEFAULT[tag])
    return LiteralType(base, values)


def is_char_literal_init(target: TpyType, actual: TpyType, expr: TpyExpr) -> bool:
    """A single-char `str` literal initializing a `char` slot.

    `char` has no coercion from `str` (a runtime string cannot narrow to one
    character), but the one-character literal is unambiguous and codegen
    renders it as a C++ char literal -- one byte, so only an ASCII
    character, which `str(c)` reads back as the same text.
    """
    return (is_char_type(target) and is_any_str_type(actual)
            and isinstance(expr, TpyStrLiteral) and len(expr.value) == 1
            and expr.value.isascii())


def unary_operand_message(op: str, operand: TpyType) -> str:
    """The refusal of unary `op` on an operand of type `operand`: the one
    text the expression analyzer and the default typer give."""
    return f"Invalid operand type for unary '{op_spelling(op)}': {operand}"


def const_expr_type(
        expr: TpyExpr,
        unaryop: 'Callable[[TpyType, str], TpyType | None] | None' = None,
        leaf_type: 'Callable[[TpyExpr], TpyType | None] | None' = None,
) -> 'TpyType | None':
    """The type a field's `_` takes from its default before the analyzer
    can judge it, or None when this early typer cannot name it. `unaryop`
    types a unary operator on a typed operand by the analyzer's rule
    (`SemanticContext.unaryop_result`), raising the analyzer's text where
    the operator refuses the operand; `leaf_type` types a call, a name or
    a dotted name by what it resolves to. Without them such an operand is
    untypable. Literal types mirror `analyze_expr`, so the analyzer
    judging the default at the filled type agrees."""
    if isinstance(expr, TpyCoerce):
        expr = expr.expr
    if isinstance(expr, TpyNoneLiteral):
        return NONE
    if isinstance(expr, TpyBoolLiteral):  # before int: bool is an int subclass
        return BOOL
    if isinstance(expr, TpyIntLiteral):
        return IntLiteralType(expr.value)
    if isinstance(expr, TpyFloatLiteral):
        return FloatLiteralType(expr.value)
    if isinstance(expr, TpyStrLiteral):
        return STR
    if isinstance(expr, TpyBytesLiteral):
        return BYTES
    # An integer constant over literals folds as analyze_expr folds it.
    const = literal_constant(expr)
    if const is not None and not const.is_float and const.value is not None:
        return IntLiteralType(const.value)
    if const is not None and const.is_float and isinstance(expr, TpyBinOp):
        # Float arithmetic over literals is a float; it folds to no
        # literal value.
        return FLOAT
    if isinstance(expr, TpyUnaryOp) and expr.op in ("-", "+", "~"):
        inner = const_expr_type(expr.operand, unaryop, leaf_type)
        # An operand whose type is deduced later (`_`) is no type yet.
        if inner is None or contains_hole(inner):
            return None
        if (isinstance(inner, FloatLiteralType) and inner.value is not None
                and expr.op != "~"):
            return FloatLiteralType(-inner.value if expr.op == "-"
                                    else inner.value)
        if unaryop is None:
            return None
        result = unaryop(inner, expr.op)
        if result is None:
            raise SemanticError(unary_operand_message(expr.op, inner),
                                expr.loc)
        return result
    if (isinstance(expr, (TpyCall, TpyMethodCall, TpyName, TpyFieldAccess))
            and leaf_type is not None):
        return leaf_type(expr)
    return None


def literal_value_from_expr(expr: TpyExpr | None) -> LiteralValue | None:
    """Return a tagged `LiteralValue` for a literal AST node, else None."""
    if expr is None:
        return None
    inner = expr.expr if isinstance(expr, TpyCoerce) else expr
    if isinstance(inner, TpyStrLiteral):
        return LiteralValue(LiteralTag.STR, inner.value)
    if isinstance(inner, TpyBoolLiteral):
        return LiteralValue(LiteralTag.BOOL, inner.value)
    n = const_tuple_index(inner)
    return LiteralValue(LiteralTag.INT, n) if n is not None else None


def bound_value_from_expr(expr: TpyExpr | None) -> LiteralValue | None:
    """The value a local bound once to `expr` holds when `expr` is a
    literal (`literal_value_from_expr`) or `None`."""
    inner = expr.expr if isinstance(expr, TpyCoerce) else expr
    if isinstance(inner, TpyNoneLiteral):
        return LiteralValue(LiteralTag.NONE, None)
    return literal_value_from_expr(expr)


def numeric_ctor_of(call: TpyExpr) -> TpyType | None:
    """The numeric class an analyzed call constructs, recognized by what it
    resolves to -- a numeric class's `__init__` -- whatever name, alias or
    module path spells it; None for any other call (a user function named
    `int64` included)."""
    if not isinstance(call, (TpyCall, TpyMethodCall)):
        return None
    fi = call.resolved_function_info
    if fi is None or fi.name != "__init__" or fi.owning_type_qname is None:
        return None
    built = get_builtin_type_obj(fi.owning_type_qname)
    return built if built is not None and is_numeric_type(built) else None


def _ctor_literal_arg(call: TpyExpr) -> TpyExpr | None:
    """The one positional argument of a fixed-int constructor call
    (`numeric_ctor_of`), else None."""
    built = numeric_ctor_of(call)
    if built is None or not is_fixed_int_type(built):
        return None
    assert isinstance(call, (TpyCall, TpyMethodCall))
    if len(call.args) != 1 or call.kwargs:
        return None
    inner = call.args[0]
    while isinstance(inner, TpyCoerce):
        inner = inner.expr
    return inner


def fixed_int_literal_value_from_expr(expr: TpyExpr) -> int | None:
    """Extract a bare integer literal or fixed-int ctor of one."""
    while isinstance(expr, TpyCoerce):
        expr = expr.expr
    value = literal_value_from_expr(expr)
    if value is not None and value.tag is LiteralTag.INT:
        assert isinstance(value.value, int) and not isinstance(value.value, bool)
        return value.value
    inner = _ctor_literal_arg(expr)
    if inner is not None:
        value = literal_value_from_expr(inner)
        if value is not None and value.tag is LiteralTag.INT:
            assert isinstance(value.value, int) and not isinstance(value.value, bool)
            return value.value
    return None


def numeric_literal_truth(expr: TpyExpr) -> bool | None:
    """The compile-time truth of a numeric literal (`2.5`, `-0.0`, `+1`,
    `int32(2)`), else None. A fixed-int ctor's literal is range-checked by
    sema, so its value is the value C++ holds."""
    if isinstance(expr, TpyUnaryOp) and expr.op in ("+", "-"):
        return numeric_literal_truth(expr.operand)
    lit = const_expr_type(expr)
    if (isinstance(lit, (IntLiteralType, FloatLiteralType))
            and lit.value is not None):
        return bool(lit.value)
    v = fixed_int_literal_value_from_expr(expr)
    return None if v is None else bool(v)


def int_type_within(inner: TpyType, outer: TpyType) -> bool:
    """Whether every value of fixed-int type `inner` is one of `outer`'s."""
    a, b = int_traits_of(inner), int_traits_of(outer)
    return (a is not None and b is not None and b.min_value <= a.min_value
            and a.max_value <= b.max_value)


def lossless_widening(source: TpyType, target: TpyType) -> bool:
    """Whether converting a value of type `source` to `target` keeps every
    value exactly within one kind: the same type, a fixed-width int into a
    wider-or-equal one or into `int`, `float32` into a float, or any
    conversion between non-numeric types the slot takes. `int` into a
    fixed-width int, an int into a float and back, `float` into `float32`
    are not."""
    if source == target:
        return True
    if not is_number_slot(source) and not is_number_slot(target):
        return True
    if is_fixed_int_type(source) and is_big_int_type(target):
        return True
    if is_fixed_int_type(source) and is_fixed_int_type(target):
        return int_type_within(source, target)
    a, b = float_traits_of(source), float_traits_of(target)
    return a is not None and b is not None and a.bits <= b.bits


def is_number(value: object) -> bool:
    """A folded int or float value (a bool is none)."""
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def is_number_slot(t: TpyType) -> bool:
    """A slot a folded number lands in by value (`lands_in`): an int or a
    float class."""
    return (int_traits_of(t) is not None or float_traits_of(t) is not None
            or is_big_int_type(t))


def lands_in(value: object, target: TpyType) -> object:
    """Folded `value` as a value of numeric class `target`: an int in a
    fixed-int's range or any int for `int`, a float or an int in a float
    class -- an int only where it converts to one value whichever way the
    conversion takes (`FloatTraits.takes_int`: a fixed-width int converts
    directly, an `int` through a double); NO_VALUE where it does not land
    (a float into an int, a bool or str argument, out of range)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return NO_VALUE
    ft = float_traits_of(target)
    if ft is not None:
        if isinstance(value, int) and not ft.takes_int(value):
            return NO_VALUE
        return ft.rounded(value)
    if isinstance(value, float):
        return NO_VALUE
    it = int_traits_of(target)
    if it is not None:
        return value if it.min_value <= value <= it.max_value else NO_VALUE
    return value if is_integer_type(target) else NO_VALUE


def constant_value(expr: TpyExpr, expr_type: 'Callable[[TpyExpr], TpyType | None]',
                   ref_value: 'Callable[[TpyExpr], tuple[bool, object]]',
                   ) -> 'tuple[object, TpyExpr | None]':
    """The compile-time value of an analyzed default and the constant read
    it is, when it is one: `(value, ref)`, each NO_VALUE / None where
    absent. `expr_type` reads an analyzed node's type, `ref_value` whether
    a node reads a constant and the constant's folded value (NO_VALUE when
    unknown). A
    literal and whatever the analyzer folds to a numeric literal type (`-(-5)`,
    `2 + 3`) are their value; a unary minus or plus over a value is that
    value when it lands in the operator's result type; a numeric class's
    constructor (`numeric_ctor_of`) of zero or one positional argument is
    the argument landed in the class, a read of a constant kept as the read
    only through a lossless widening of one kind (`lossless_widening`)."""
    while isinstance(expr, TpyCoerce):
        expr = expr.expr
    if isinstance(expr, TpyBoolLiteral):
        return expr.value, None
    if isinstance(expr, (TpyStrLiteral, TpyBytesLiteral)):
        return expr.value, None
    if isinstance(expr, TpyNoneLiteral):
        return None, None
    t = expr_type(expr)
    if isinstance(t, (IntLiteralType, FloatLiteralType)) and t.value is not None:
        return t.value, None
    is_read, read_value = ref_value(expr)
    if is_read:
        return read_value, expr
    if isinstance(expr, TpyUnaryOp) and expr.op in ("-", "+"):
        inner, _ref = constant_value(expr.operand, expr_type, ref_value)
        if inner is NO_VALUE or isinstance(inner, bool) or t is None:
            return NO_VALUE, None
        if not isinstance(inner, (int, float)):
            return NO_VALUE, None
        return lands_in(-inner if expr.op == "-" else inner, t), None
    built = numeric_ctor_of(expr)
    if built is None:
        return NO_VALUE, None
    assert isinstance(expr, (TpyCall, TpyMethodCall))
    if expr.kwargs or len(expr.args) > 1:
        return NO_VALUE, None
    if not expr.args:
        return lands_in(0, built), None
    arg = expr.args[0]
    inner, ref = constant_value(arg, expr_type, ref_value)
    landed = lands_in(inner, built) if inner is not NO_VALUE else NO_VALUE
    if ref is not None:
        # The read is kept only through a lossless widening of one kind.
        arg_t = expr_type(arg)
        if arg_t is not None and lossless_widening(unwrap_readonly(arg_t),
                                                   built):
            return landed, ref
        return landed, None
    return landed, None


def enriched_literal(ctx: 'SemanticContext', arg_t: TpyType,
                     arg: 'TpyExpr | None') -> TpyType:
    """Argument `arg` of type `arg_t` as overload ranking sees it where the
    set ranks literals (`ranks_literals`), for a written argument and an
    omitted one's default alike: a literal or a local proven to hold
    literals is its `Literal`."""
    if is_str_type(arg_t) and isinstance(arg, TpyStrLiteral):
        return LiteralType(STR, (LiteralValue(LiteralTag.STR, arg.value),))
    if isinstance(arg_t, IntLiteralType) and arg_t.value is not None:
        return LiteralType(INT32, (LiteralValue(LiteralTag.INT, arg_t.value),))
    if is_bool_type(arg_t) and isinstance(arg, TpyBoolLiteral):
        return LiteralType(BOOL, (LiteralValue(LiteralTag.BOOL, arg.value),))
    if isinstance(peel_coerce(arg) if arg is not None else None, TpyName):
        values = source_values(ctx, arg)
        lit = proven_literal(values, arg_t) if values else None
        if lit is not None:
            return lit
    return arg_t


def ranks_literals(candidates: 'Iterable[FunctionInfo]') -> bool:
    """Whether a call to `candidates` ranks literals as their `Literal`
    (`enriched_literal`): some candidate has a `Literal`
    parameter, so protocol-based matching (`hash(Hashable)`) keeps the
    plain types elsewhere."""
    return any(holds_literal(p.type) for c in candidates for p in c.params)
