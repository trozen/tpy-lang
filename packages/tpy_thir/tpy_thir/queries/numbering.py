"""Numbers for the values and statements of a function."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from typing import Any

from ..model.decls import FunctionDecl
from ..model.nodes import Stmt, Value, is_part, split_parts


def number(fn: FunctionDecl,
           line_of: Callable[[Value | Stmt], int | None] | None = None) -> FunctionDecl:
    """`fn` with every value and statement numbered from 0: operands, then what uses
    them, then the bodies of a statement. Arguments are numbered as the parameters stand,
    whatever `Call.order` says. Done once, since answers are keyed by the numbers.

      `line_of`: the source line of a node of `fn` as passed in; the result has them in
          `lines`.
    """
    count = 0
    lines: dict[int, int] = {}

    def rebuild(x: Any) -> Any:
        nonlocal count
        if isinstance(x, tuple):
            return tuple(rebuild(e) for e in x)
        if not is_part(x):
            return x
        before, after = split_parts(x)
        new: dict[str, Any] = {n: rebuild(getattr(x, n)) for n in before if n != "number"}
        if isinstance(x, (Value, Stmt)):
            if x.number is not None:
                raise ValueError("the function is numbered already")
            new["number"] = count
            line = line_of(x) if line_of is not None else None
            if line is not None:
                lines[count] = line
            count += 1
        new |= {n: rebuild(getattr(x, n)) for n in after}
        return replace(x, **new)

    return replace(fn, body=rebuild(fn.body), lines=lines or fn.lines)
