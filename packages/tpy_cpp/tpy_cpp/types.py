"""Types and constants, and how one piece of C++ stands in another."""

from __future__ import annotations

from enum import IntEnum

from tpy_mir import type_name
from tpy_thir import Bool, FixedInt, Literal, Type, Unit

from .errors import NotPrinted


class Level(IntEnum):
    """How strongly the outermost part of a text holds together: what is weaker than
    its place asks for stands in parentheses."""
    TEXT = 0  # of a native function: anything may stand in it
    ANY = 1
    OR = 2
    AND = 3
    COMPARISON = 4
    SUM = 5
    UNARY = 6
    PRIMARY = 7


Text = tuple[str, Level]


def type_text(t: Type) -> str:
    if isinstance(t, Bool):
        return "bool"
    if isinstance(t, FixedInt):
        return f"{'' if t.signed else 'u'}int{t.bits}_t"
    if isinstance(t, Unit):
        return "void"
    raise NotPrinted(f"the type {type_name(t)}")


def literal(v: Literal) -> Text:
    if isinstance(v.value, bool):
        return "true" if v.value else "false", Level.PRIMARY
    if isinstance(v.value, int) and v.type == FixedInt(32):
        if v.value == -2**31:
            # Without its sign the number is none of the type, and its name in C is a macro.
            return "-2147483647 - 1", Level.SUM
        return str(v.value), Level.UNARY if v.value < 0 else Level.PRIMARY
    raise NotPrinted(f"a constant of the type {type_name(v.type)}", v)
