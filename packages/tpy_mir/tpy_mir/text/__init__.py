"""The text form of MIR: a body, or a program with its results.

The program comes first, in THIR's text form, then per function what a call of it does and
what the analysis answered, one row on a line:

    result f
      replaces r.name line 12
      saves[#4] = [(#0, own)]
      storage[n] = view
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import overload

from tpy_thir import FuncId, Program, index_of
from tpy_thir import to_text as thir_text

from ..model.blocks import MirBody
from ..model.results import MirResult, Summary
from .blocks import body_text
from .results import result_text

__all__ = ["to_text"]


@overload
def to_text(program: Program, what: MirBody) -> str: ...
@overload
def to_text(program: Program, what: Mapping[FuncId, MirResult],
            summaries: Mapping[FuncId, Summary]) -> str: ...
def to_text(program: Program, what: MirBody | Mapping[FuncId, MirResult],
            summaries: Mapping[FuncId, Summary] | None = None) -> str:
    """One body of the program; or the program with the results and summaries of its functions."""
    functions = index_of(program).functions
    if isinstance(what, MirBody):
        return body_text(program, functions[what.function], what)
    assert summaries is not None
    parts = [thir_text(program)]
    parts += ["\n".join(result_text(program, functions[id], r, summaries[id])) + "\n"
              for id, r in what.items()]
    return "\n".join(parts)
