"""The hint a write through a readonly method result carries
(`implicit_readonly_result_hint`): it names the cause that made the result
readonly, `@pure` before a frozen class before the dunder rule."""

from __future__ import annotations

import pytest

from ..diagnostics import SemanticError
from ..thir.testutil import _compile

SOURCE = """\
from dataclasses import dataclass
from tpy import int32, pure

class Item:
    n: int32
    def __init__(self) -> None:
        self.n = 0
    def __eq__(self, o: "Item") -> bool:
        return self.n == o.n
    def __hash__(self) -> int:
        return hash(self.n)

@dataclass(frozen=True)
class Frozen:
    item: Item

    {decorator}
    def get(self) -> Item:
        return self.item

def main() -> None:
    f = Frozen(Item())
    f.get().n = 5
"""


@pytest.mark.parametrize("decorator, hint", [
    # `@pure` in a frozen class: the decorator is named first.
    ("@pure", r"'@pure' method 'get' returns it readonly; drop @pure, or "
              r"copy\(\) the result"),
    ("", r"method 'get' of a frozen record returns it readonly; mark it "
         r"@readonly\(False\), or copy\(\) the result"),
], ids=["frozen_pure", "frozen"])
def test_readonly_result_hint_names_the_cause(decorator: str, hint: str) -> None:
    with pytest.raises(SemanticError, match=hint):
        _compile(SOURCE.format(decorator=decorator))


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
