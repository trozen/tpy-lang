"""The `@cpp_template` brace grammar: the placeholder scan every question
about which operands a template spells asks, and the expansion.

Light on purpose: the parser imports it, so of the compiler it imports
only the error class.

Grammar follows Python str.format: `{{` / `}}` are literal braces, `{N}` is
the N-th runtime operand, `{self}` the receiver, and any other field (`{cpp}`,
a type parameter such as `{T}`) a type placeholder sema substitutes before
expansion.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from .codegen_error import CodeGenError

if TYPE_CHECKING:
    from .typesys import TpyType


@dataclass(frozen=True)
class TemplatePlaceholders:
    """The placeholder occurrences of one template body."""
    # `{N}` keyed on int(N), so `{0}` and `{00}` count as the same operand.
    positional: 'Counter[int]' = field(default_factory=Counter)
    self_uses: int = 0
    # The type placeholders (`{cpp}`, `{T}`), by name.
    named: 'Counter[str]' = field(default_factory=Counter)
    # The first brace-grammar violation, or None when the body is well formed.
    malformed: str | None = None


def scan_template_placeholders(tmpl: str) -> TemplatePlaceholders:
    positional: Counter[int] = Counter()
    named: Counter[str] = Counter()
    self_uses = 0
    i, n = 0, len(tmpl)
    while i < n:
        c = tmpl[i]
        if c == "{":
            if i + 1 < n and tmpl[i + 1] == "{":
                i += 2
                continue
            close = tmpl.find("}", i + 1)
            if close == -1:
                return TemplatePlaceholders(
                    positional, self_uses, named,
                    "unmatched '{' (use '{{' for a literal brace)")
            name = tmpl[i + 1:close]
            if name == "self":
                self_uses += 1
            # str.isdigit also admits digits int() refuses (`{\u00b2}`).
            elif name.isascii() and name.isdigit():
                positional[int(name)] += 1
            elif name.isidentifier():
                named[name] += 1
            else:
                return TemplatePlaceholders(
                    positional, self_uses, named,
                    f"invalid placeholder '{{{name}}}' (use '{{{{' and "
                    f"'}}}}' for literal braces)")
            i = close + 1
        elif c == "}":
            if i + 1 < n and tmpl[i + 1] == "}":
                i += 2
                continue
            return TemplatePlaceholders(
                positional, self_uses, named,
                "unmatched '}' (use '}}' for a literal brace)")
        else:
            i += 1
    return TemplatePlaceholders(positional, self_uses, named, None)


def expand_cpp_template(template: str, self_val: 'str | None' = None, *args: str,
                        self_type: 'TpyType | None' = None,
                        unevaluated: bool = False) -> str:
    """Substitute {self}, {cpp}, and positional {0}, {1}, ... into a
    @cpp_template body.

    Brace grammar follows Python str.format: `{{`/`}}` emit a literal
    `{`/`}` (so a template can spell C++ brace-init / lambda / scope
    braces), and a lone unescaped brace / unknown field / out-of-range
    index raises CodeGenError. Substituted values are inserted verbatim
    and never re-scanned, so C++ braces inside an argument (e.g.
    `std::vector<int>{30}`) can't be mistaken for placeholders. self_val
    is None for free functions (no receiver); a {self} is then an error.
    Every passed positional operand must be substituted: an operand the
    template never spells would never be evaluated, so that is an internal
    error. The receiver is exempt: a static / class method template called
    through an instance spells no {self} (BUGS.md#static-template-call-drops-receiver).
    `unevaluated` marks an unevaluated context (a concept requirement over
    `std::declval` operands), where an unspelled operand runs nothing.
    """
    if self_type is not None and "{cpp}" in template:
        template = template.replace("{cpp}", self_type.to_cpp())
    out: list[str] = []
    i = 0
    n = len(template)
    while i < n:
        c = template[i]
        if c == '{':
            if i + 1 < n and template[i + 1] == '{':
                out.append('{')
                i += 2
                continue
            close = template.find('}', i + 1)
            if close == -1:
                raise CodeGenError(
                    f"Unmatched '{{' in C++ template (use '{{{{' for a literal "
                    f"brace): {template}"
                )
            field = template[i + 1:close]
            if field == 'self':
                if self_val is None:
                    raise CodeGenError(
                        f"'{{self}}' placeholder is only valid in method templates: "
                        f"{template}"
                    )
                out.append(self_val)
            elif field == 'cpp':
                # Resolved up front from self_type; if it survives to here the
                # caller had no type context -- preserve it literally rather
                # than erroring, leaving the malformed C++ for the C++ compiler.
                out.append('{cpp}')
            elif field.isascii() and field.isdigit():
                idx = int(field)
                if idx >= len(args):
                    raise CodeGenError(
                        f"Unreplaced placeholder {{{field}}} in C++ template: {template}"
                    )
                out.append(args[idx])
            else:
                raise CodeGenError(
                    f"Invalid placeholder '{{{field}}}' in C++ template (use "
                    f"'{{{{' and '}}}}' for literal braces): {template}"
                )
            i = close + 1
        elif c == '}':
            if i + 1 < n and template[i + 1] == '}':
                out.append('}')
                i += 2
                continue
            raise CodeGenError(
                f"Unmatched '}}' in C++ template (use '}}}}' for a literal "
                f"brace): {template}"
            )
        else:
            out.append(c)
            i += 1
    used = scan_template_placeholders(template).positional
    dropped = [f"{{{k}}}" for k in range(len(args)) if k not in used]
    if dropped and not unevaluated:
        raise CodeGenError(
            f"internal error: C++ template never substitutes operand(s) "
            f"{', '.join(dropped)}, so they would not be evaluated: "
            f"{template}")
    return ''.join(out)
