"""Rewrite the tables of the generated-program sweeps (tests/sweeps/).

    uv run python tests/update_sweeps.py                 # every sweep
    uv run python tests/update_sweeps.py ref_sink

Every refused cell costs an analysis of its program, so all four take minutes.
"""

from __future__ import annotations

import argparse
import sys
import tempfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from sweeps import SWEEPS
from sweeps.survey import Row, survey

WORKERS = 4


def _survey_program(name: str, program: str, cells: list[str], work_dir: str) -> dict[str, Row]:
    return survey(SWEEPS[name], program, cells, Path(work_dir))


def update(name: str) -> None:
    sweep = SWEEPS[name]
    table: dict[str, Row] = {}
    with tempfile.TemporaryDirectory(prefix=f"sweep_{name}_") as work_dir:
        with ProcessPoolExecutor(WORKERS) as pool:
            for rows in [pool.submit(_survey_program, name, program, cells, work_dir)
                         for program, cells in sweep.programs().items()]:
                table.update(rows.result())
    # A row's lead cell may sit in another program than the rest of the row.
    table = {cell: row for cell, row in table.items() if sweep.in_table(cell, table)}
    old = sweep.table() if sweep.table_path.exists() else {}
    sweep.write_table(table)
    moved = sum(old.get(cell) != table.get(cell) for cell in old.keys() | table.keys())
    print(f"{name}: {len(table)} cells, {moved} moved")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sweeps", nargs="*", choices=[*SWEEPS, []], metavar="sweep")
    for name in parser.parse_args().sweeps or SWEEPS:
        update(name)
    return 0


if __name__ == "__main__":
    sys.exit(main())
