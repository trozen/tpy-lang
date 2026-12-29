"""A truth test calls the operand's dunder: an erased operand whose protocol
declares none is refused at every position."""

from __future__ import annotations

import pytest

from ..diagnostics import SemanticError
from ..thir.testutil import _compile

ERASED_TRUTH = """\
from typing import Protocol
from tpy import dynamic, int32, readonly

@dynamic
class Sized2(Protocol):
    @readonly
    def __len__(self) -> int32: ...

def f(x: Sized2, y: Sized2) -> bool:
    {stmt}
    return True
"""


@pytest.mark.parametrize("stmt", [
    "b = not x",
    "b = bool(x)",
    "b = 1 if x else 0",
    "b = bool(x and y)",
    "assert x",
    "while x:\n        break",
])
def test_dynamic_protocol_without_bool_refused_at_every_position(
        stmt: str) -> None:
    # The case error_truth_dynamic_no_bool stops at its `if`; the other
    # truth positions refuse the same way (`check_erased_truth_leaves`).
    with pytest.raises(SemanticError,
                       match=r"Cannot test the truth of a 'Sized2' value: "
                             r"its @dynamic protocol declares no __bool__"):
        _compile(ERASED_TRUTH.format(stmt=stmt))
