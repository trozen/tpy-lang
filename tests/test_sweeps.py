"""The generated-program sweeps (tests/sweeps/) answer as their tables say.

A cell that moved is either a defect or an intended change: then rerun
`uv run python tests/update_sweeps.py <sweep>` and say so in the commit.
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path

import pytest

import fork_compile
from sweeps import SWEEPS
from sweeps.survey import OK, Row, survey

# A refused cell costs a compile of its own; an item carries a few of them.
_REFUSED_PER_ITEM = 6


def _accepted_items() -> list:
    out = []
    for name, sweep in SWEEPS.items():
        table = sweep.table()
        for program, cells in sweep.programs().items():
            accepted = [c for c in cells if c in table and table[c][0] == OK]
            if accepted:
                out.append(pytest.param(name, program, accepted, id=f"{name}-{program}"))
    return out


def _refused_items() -> list:
    out = []
    for name, sweep in SWEEPS.items():
        table = sweep.table()
        for program, cells in sweep.programs().items():
            refused = [c for c in cells if c in table and table[c][0] != OK]
            for i in range(0, len(refused), _REFUSED_PER_ITEM):
                out.append(pytest.param(name, program, refused[i:i + _REFUSED_PER_ITEM],
                                        id=f"{name}-{program}-{i}"))
    return out


def _check(name: str, got: dict[str, Row], cells: list[str]) -> None:
    table = SWEEPS[name].table()
    moved = [f"{c}: {table[c]} -> {got.get(c)}" for c in cells if got.get(c) != table[c]]
    if moved:
        pytest.fail("moved:\n  " + "\n  ".join(moved), pytrace=False)


@pytest.mark.parametrize("name, program, cells", _accepted_items())
def test_accepted_cells(name: str, program: str, cells: list[str], tmp_path: Path,
                        request) -> None:
    _check(name, survey(SWEEPS[name], program, cells, tmp_path,
                        fork_compile.enabled(request.config)), cells)


@pytest.mark.parametrize("name, program, cells", _refused_items())
def test_refused_cells(name: str, program: str, cells: list[str], tmp_path: Path,
                       request) -> None:
    got: dict[str, Row] = {}
    for cell in cells:
        got.update(survey(SWEEPS[name], program, [cell], tmp_path,
                          fork_compile.enabled(request.config)))
    _check(name, got, cells)


@pytest.mark.parametrize("name", SWEEPS)
def test_the_table_holds_the_generated_cells(name: str) -> None:
    """The items above come from the table, so a truncated one would pass
    them. A cell is missing only where its row's lead cell is refused."""
    sweep, table = SWEEPS[name], SWEEPS[name].table()
    generated = Counter(cell for cells in sweep.programs().values() for cell in cells)
    assert set(generated.values()) == {1}
    assert table.keys() == {cell for cell in generated if sweep.in_table(cell, table)}
