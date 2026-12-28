"""The type two numbers are compared in, and the words of the refusal where
there is none."""

from __future__ import annotations

from typing import NamedTuple

from ..type_def_registry import (enum_info_of, float_traits_of,
                                 int_traits_of, is_big_int_type, is_bool_type,
                                 is_fixed_int_type, is_float32_type,
                                 is_int_enum_type)
from ..typesys import (BIGINT, FLOAT, INT32, INT64, FloatLiteralType,
                       IntLiteralType, LiteralType, OptionalType, TpyType,
                       is_any_float_type, is_any_int_type, is_float_type,
                       is_number_literal, same_class, unwrap_qualifiers)
from .literal_utils import lossless_widening
from .numeric_lattice import fixed_int_range_contains, smallest_common_int


def is_number_type(t: TpyType) -> bool:
    return (is_any_int_type(t) or is_any_float_type(t) or is_bool_type(t)
            or is_int_enum_type(t))


def are_numbers(a: TpyType, b: TpyType) -> bool:
    """Whether two values compared inside a container are numbers, None
    aside."""
    return is_number_type(payload(a)) and is_number_type(payload(b))


def enum_beside_number(t: TpyType, other: TpyType) -> bool:
    """Whether `t` is an IntEnum compared with a number of another type."""
    return (is_int_enum_type(t) and is_number_type(other)
            and not same_class(t, other))


def bool_beside_float(a: TpyType, b: TpyType) -> bool:
    """Whether one is a bool and the other a float that may be a NaN, which
    a constant is not."""
    a, b = unwrap_qualifiers(a), unwrap_qualifiers(b)
    return (is_bool_type(a) and is_float_type(b)
            or is_bool_type(b) and is_float_type(a))


def payload(t: TpyType) -> TpyType:
    t = unwrap_qualifiers(t)
    return unwrap_qualifiers(t.inner) if isinstance(t, OptionalType) else t


def own_number_type(t: TpyType) -> TpyType:
    """The type number `t` has by itself: an IntEnum's underlying one; a
    constant's by its value alone, whatever the default int, so that a
    program compares the same under every setting."""
    if isinstance(t, LiteralType):
        return t.base_type
    if is_int_enum_type(t):
        return enum_info_of(t).underlying_type
    if isinstance(t, FloatLiteralType):
        return FLOAT
    if isinstance(t, IntLiteralType):
        return next((c for c in (INT32, INT64) if t.value is None
                     or fixed_int_range_contains(c, t.value)), BIGINT)
    return t


def _holds(t: TpyType, other: TpyType) -> bool:
    """Whether number type `t` has every value of `other`, a constant's one
    value."""
    if is_number_literal(other) and other.value is not None:
        if is_float_type(t):
            return float_traits_of(t).rounded(other.value) == other.value
        return isinstance(other, IntLiteralType) and (
            is_big_int_type(t) or is_fixed_int_type(t)
            and fixed_int_range_contains(t, other.value))
    other = own_number_type(other)
    if t == other or is_bool_type(other):
        return True
    if is_bool_type(t):
        return False
    bits = int_traits_of(other)
    if is_float_type(t) and bits is not None:
        return bits.bits - bits.signed <= float_traits_of(t).significand_bits
    return lossless_widening(other, t)


def comparison_type(a: TpyType, b: TpyType) -> TpyType | None:
    """The type numbers `a` and `b` compare in: the one of the two that has
    every value of the other, a constant taking the other side's type where
    that has its value. None when neither has."""
    sides = sorted(((a, b), (b, a)), key=lambda s: is_number_literal(s[0]))
    return next((own for t, other in sides
                 if _holds(own := own_number_type(t), other)), None)


class Refusal(NamedTuple):
    """Two numbers written beside each other that do not compare there, their
    types as the program has them: no type has every value of both, or one
    of the reasons below."""
    left: TpyType
    right: TpyType
    # `left in ...`, `right` the type of the elements.
    among: bool = False
    # The type a lookup's needle must have, where that is not any number.
    key: TpyType | None = None
    # An IntEnum where the lowering does not convert it to its number: under
    # an Optional, in a tuple or beside a container's elements.
    enum: bool = False
    # An element of a `list[bool]` beside an `int`, in a tuple literal: C++
    # reads the element as a proxy that compares with no `int`.
    list_bit: bool = False
    # A bool beside a float where tuples are ordered: C++ has no three-way
    # comparison of the two, so `std::tuple` takes a NaN for equal.
    nan_order: bool = False
    # A tuple's element the pair is in, counted from 0.
    element: int | None = None
    # Whether a cast written around the side takes effect there.
    left_written: bool = True
    right_written: bool = True
    # One of several refused in one literal, so that rewriting this constant
    # leaves the others.
    of_several: bool = False

    def text(self) -> str:
        left, right = _named(self.left), _named(self.right)
        said = (f"Cannot look for {left} among {right} values" if self.among
                else f"Cannot {'order' if self.nan_order else 'compare'} "
                     f"{left} with {right}")
        if self.element is not None:
            said += f" in element {self.element} of the tuples"
        if self.nan_order:
            return (f"{said}: the answer would differ from Python's for a "
                    "NaN. Write float(...) for the bool")
        if self.enum:
            return f"{said}: an IntEnum there does not compare as its number"
        if self.list_bit:
            return (f"{said}: an element of a list[bool] there does not "
                    "compare with int. Write bool(...) around the element")
        return f"{said}: {self._reason()}{self._remedy()}"

    def _reason(self) -> str:
        sides = self.left, self.right
        const = next((s for s in sides if is_number_literal(s)), None)
        if const is None:
            return "neither type has every value of the other"
        if all(map(is_number_literal, sides)):
            return "no number type has both"
        other = own_number_type(payload(
            self.right if const is self.left else self.left))
        if const.value is None:
            return f"{other} may not have it"
        return (f"{other} has no such value"
                if isinstance(const, IntLiteralType) else
                f"float does not have every {other}")

    def _remedy(self) -> str:
        """`. Write ...`, the cast one that compiles where it is written;
        "" for an Optional, an IntEnum or a tuple's element, which take
        none in place, and for a constant whose value sema does not know."""
        sides = self.left, self.right
        if (self.element is not None or all(map(is_number_literal, sides))
                or any(is_number_literal(t) and t.value is None for t in sides)
                or any(isinstance(t, OptionalType) or is_int_enum_type(t)
                       for t in sides)):
            return ""
        for const, other in (sides, sides[::-1]):
            if (isinstance(const, FloatLiteralType)
                    and const.value.is_integer()
                    and (int_traits_of(other) or is_big_int_type(other))):
                return ("" if self.of_several
                        else _write_whole(const.value, other))
        to = smallest_common_int(*map(own_number_type, sides)) or FLOAT
        if self.key is not None and is_float32_type(self.key):
            to = self.key
        # A cast that rounds goes around the side that needs it.
        casts = [t for t, other, written in (
            (self.left, self.right, self.left_written),
            (self.right, self.left, self.right_written))
            if written and not is_number_literal(t)
            and comparison_type(to, other) is not None]
        if not casts:
            # `-1 in us`: only the constant can take the cast.
            return (f". Write {to}({self.left.value})"
                    if isinstance(self.left, IntLiteralType)
                    and comparison_type(to, self.right) is not None
                    and _holds(to, self.left)
                    and len(str(self.left.value)) <= 20 else "")
        if len(casts) == 2:
            return f". Write {to}(...) around one of them"
        return f". Write {to}(...) around the {casts[0]}" + (
            "" if _holds(to, casts[0]) else " (exact only up to 2**"
            f"{float_traits_of(to).significand_bits})")


def _write_whole(value: float, other: TpyType) -> str:
    """The exact way to write whole float constant `value` beside integer
    type `other`; "" where that needs a cast of its own."""
    if comparison_type(IntLiteralType(int(value)), other) is None:
        return ""
    digits = str(int(value))
    spelled = repr(value).replace("e+", "e")
    return f". Write {digits if len(digits) <= 12 else f'int({spelled})'}"


def _named(t: TpyType) -> str:
    if not is_number_literal(t):
        return str(t.base_type if isinstance(t, LiteralType) else t)
    if t.value is None:
        return "a constant of unknown value"
    said = repr(t.value)
    if len(said) > 24:
        said = f"{said[:12]}... ({len(said)} digits)"
    return f"the constant {said}"
