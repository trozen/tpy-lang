"""Types and constants, and how one piece of C++ stands in another."""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Mapping
from enum import IntEnum

from tpy_mir import type_name
from tpy_thir import (
    BigInt, Binding, Bytes, Char, ClassId, ClassType, FixedInt, Float, Index, Literal, Ref, Str,
    Type, Unit, view_can_change,
)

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
    PRODUCT = 6
    UNARY = 7
    PRIMARY = 8
    MADE = 9  # `T(x)`: as strong, but a statement that is nothing else declares an `x`


Text = tuple[str, Level]


def within(text: Text, level: Level) -> str:
    return text[0] if text[1] >= level else f"({text[0]})"


def on_its_own(text: Text) -> str:
    """As a statement, which does not begin with a type."""
    return f"({text[0]})" if text[1] is Level.MADE else within(text, Level.ANY)


class Types:
    """The C++ of the types of one program, and of the constants that name theirs. A type is
    written as the library declares it. The output has two names of its own: `void`, and the
    `int64_t` in a large constant of `int`.

      `is_kept`: as `print_program` has it.
      `class_name`: how a class of the program is written, which depends on the place.
    """

    def __init__(self, index: Index, is_kept: Callable[[str], bool],
                 class_name: Callable[[ClassId], str]) -> None:
        self.index, self.is_kept, self.class_name = index, is_kept, class_name
        self.declared = {b.type: b.bindings for b in index.program.builtins}

    def text(self, t: Type) -> str:
        if isinstance(t, Unit):
            return "void"
        if isinstance(t, Ref):
            return f"{self.lent(t)}&"
        if isinstance(t, ClassType) and self.index.is_plain(t.id):
            return self.class_name(t.id)
        name = self.name(self.declared.get(t, {}))
        # Nothing can be done with a `char` yet, so none is let in by its name alone.
        if name is None or isinstance(t, Char):
            raise NotPrinted(f"the type {type_name(t)}")
        return name

    def pointer(self, t: Ref) -> str:
        """The type of a variable that can refer to one object after another."""
        return f"{self.lent(t)}*"

    def lent(self, t: Ref) -> str:
        return f"{'const ' if t.readonly else ''}{self.text(t.target)}"

    def shared(self, t: Type) -> str:
        """The type of a variable that looks at a value which another one holds."""
        if not view_can_change(t):
            return f"const {self.text(t)}&"
        view = self.index.views.get(t)
        name = self.name(view.native.bindings) if view is not None and view.native else None
        if name is None:
            # A reference cannot be pointed elsewhere, as the analysis takes for granted.
            raise NotPrinted(f"a view of the type {type_name(t)}")
        return name

    def name(self, bindings: Mapping[str, Binding]) -> str | None:
        """The declared name, with `::` before it, as a name of the program may be the same. Not
        in `std::`, and not before a word that C++ keeps for itself (`long int`), where no name of
        the program is and `::` may not stand."""
        binding = bindings.get("cpp")
        if binding is None:
            return None
        name = binding.text.removeprefix("::")
        kept = name.startswith("std::") if "::" in name else self.is_kept(name.split()[0])
        return name if kept else f"::{name}"

    def literal(self, v: Literal) -> Text:
        """A constant where its place says the type, see `typed_literal`."""
        if isinstance(v.value, bool):
            return "true" if v.value else "false", Level.PRIMARY
        if isinstance(v.value, int) and isinstance(v.type, FixedInt):
            if v.value in (-2**31, -2**63):
                # Without its sign the number is none of the type, and its name in C is a macro.
                return f"{v.value + 1} - 1", Level.SUM
            suffix = "u" if v.value >= 2**63 else ""
            return f"{v.value}{suffix}", Level.UNARY if v.value < 0 else Level.PRIMARY
        if isinstance(v.value, int) and isinstance(v.type, BigInt):
            return f"{self.text(v.type)}{_from(v.value)}", Level.PRIMARY
        if isinstance(v.value, float) and isinstance(v.type, Float):
            if not math.isfinite(v.value):
                # Python has no word for these: a constant that is too large, or one worked out.
                which = "quiet_NaN" if math.isnan(v.value) else "infinity"
                text = f"std::numeric_limits<{self.text(v.type)}>::{which}()"
                return (f"-{text}", Level.UNARY) if v.value < 0 else (text, Level.PRIMARY)
            # Python writes as many digits as give the same number again.
            text = f"{v.value!r}{'f' if v.type.bits == 32 else ''}"
            return text, Level.UNARY if text.startswith("-") else Level.PRIMARY
        if isinstance(v.value, str) and isinstance(v.type, Str):
            return _text(v, False)
        if isinstance(v.value, bytes) and isinstance(v.type, Bytes):
            return f"::tpy::bytes_literal({_quoted(v.value)}, {len(v.value)})", Level.PRIMARY
        raise NotPrinted(f"a constant of the type {type_name(v.type)}", v)

    def typed_literal(self, v: Literal) -> Text:
        """A constant where C++ takes the type from the constant itself, and so another function
        for another type."""
        if isinstance(v.type, FixedInt) and v.type != FixedInt(32):
            return f"static_cast<{self.text(v.type)}>({self.literal(v)[0]})", Level.PRIMARY
        if isinstance(v.type, Str):
            return _text(v, True)
        return self.literal(v)


def has_suffix(v: Literal, typed: bool) -> bool:
    """Whether a constant is written as `"x"sv`, which C++ has to be told the meaning of.
    `typed`: by `typed_literal`. Without the suffix it is a pointer: two of these are compared
    by where they point, and C++ looks for the end itself, at the first zero byte."""
    return isinstance(v.value, str) and (typed or "\0" in v.value)


def _text(v: Literal, typed: bool) -> Text:
    return f"{_quoted(_utf8(v))}{'sv' if has_suffix(v, typed) else ''}", Level.PRIMARY


def _utf8(v: Literal) -> bytes:
    assert isinstance(v.value, str)
    try:
        return v.value.encode()
    except UnicodeEncodeError:
        raise NotPrinted("a text with half a character in it", v) from None


_ESCAPED = {ord(c): "\\" + x for c, x in (
    ("\\", "\\"), ('"', '"'), ("\n", "n"), ("\r", "r"), ("\t", "t"))}


def _quoted(data: bytes) -> str:
    """Bytes between quotes. An octal number has three digits at most, so what follows is never
    read as a part of it, as it would be after a hexadecimal one."""
    text = "".join(_ESCAPED.get(b) or (chr(b) if 32 <= b < 127 else f"\\{b:03o}") for b in data)
    # Two question marks in a row may start a trigraph, which C++ compilers warn of.
    return '"' + re.sub(r"(?<=\?)\?", r"\\?", text) + '"'


def _from(n: int) -> str:
    """What makes an `int` of this size. Each constant has exactly the type that one of the
    constructors takes, on every machine."""
    if abs(n) < 2**31:
        return f"({n})"
    if n == -2**63:
        # Without its sign the number is none of the type.
        return f"(static_cast<int64_t>({n + 1}LL - 1))"
    if abs(n) < 2**63:
        return f"(static_cast<int64_t>({n}LL))"
    return f'::from_str("{n}")'
