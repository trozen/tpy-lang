"""The text form of MIR: a body, or a program with its results.

The program comes first, in THIR's text form, then per function what the analysis
answered, one row on a line:

    result f
      replaces r.name line 12
      saves[#4] = [(#0, own)]
      storage[n] = view
"""

from __future__ import annotations

from collections.abc import Mapping

from tpy_thir import FuncId, Program, index_of
from tpy_thir import to_text as thir_text

from ..model.blocks import MirBody
from ..model.results import MirResult
from .blocks import body_text
from .results import result_text

__all__ = ["to_text"]


def to_text(program: Program, what: MirBody | Mapping[FuncId, MirResult]) -> str:
    """One body of the program; or the program with its results."""
    functions = index_of(program).functions
    if isinstance(what, MirBody):
        return body_text(program, functions[what.function], what)
    parts = [thir_text(program)]
    parts += ["\n".join(result_text(program, functions[id], r)) + "\n" for id, r in what.items()]
    return "\n".join(parts)
