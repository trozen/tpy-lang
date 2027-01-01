"""Constants as the types that their places give them."""

from __future__ import annotations

import math
import struct
from fractions import Fraction
from typing import TypeAlias

from tpy_thir import BigInt, FixedInt, Float, Literal, Type

from .errors import NotSupported


# A `bool` is an `int`, too.
Constant: TypeAlias = int | float | str | bytes


def literal_of(value: Constant, t: Type, line: int | None) -> Literal:
    """A constant whose place gives it the type `t`."""
    if isinstance(value, (bool, str, bytes)):
        return Literal(value, t)
    found = as_type(value, t)
    if found is None and isinstance(value, int) and isinstance(t, Float):
        raise NotSupported(line, "a whole number too large for a float")
    if found is None:
        raise NotSupported(line, f"the constant {value} as another type than its own")
    return Literal(found, t)


def as_type(number: int | float, t: Type) -> int | float | None:
    """A constant as one of the type `t`, as the program would convert it. None: it has to be
    converted at run time, where it fails or loses its fraction."""
    if isinstance(t, BigInt):
        return number if isinstance(number, int) else None
    if isinstance(t, FixedInt):
        low = -(1 << t.bits - 1) if t.signed else 0
        return number if isinstance(number, int) and low <= number < low + (1 << t.bits) else None
    if not isinstance(t, Float):
        return None
    try:
        if t.bits == 32 and isinstance(number, int):
            # At once to the 24 bits it has: by way of a `float` it would be rounded twice.
            unit = 1 << max(abs(number).bit_length() - 24, 0)
            number = round(Fraction(number, unit)) * unit
        found = float(number)
        if t.bits == 32 and math.isfinite(found):
            [found] = struct.unpack("f", struct.pack("f", found))
    except OverflowError:
        return None
    return found
