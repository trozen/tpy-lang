"""The checker: what has to hold for a program before anybody may read it.

It follows from the declarations alone. A form of a node that has no
rules here yet is refused, so nothing unchecked gets through. Of one mistake
only the innermost place is reported: what is around it has no type then."""

from __future__ import annotations

from ..model.decls import Program
from ..text.names import known
from .bodies import FunctionBody
from .declarations import Declarations
from .rules import RULES, Problem

__all__ = ["RULES", "Problem", "check"]


def check(program: Program) -> tuple[Problem, ...]:
    """What is wrong with `program`; nothing when it may be used."""
    index, names = known(program).index, known(program).names
    out = Declarations(program, index, names).run()
    for fn in program.functions:
        out += FunctionBody(index, names, fn).run()
    return tuple(out)
