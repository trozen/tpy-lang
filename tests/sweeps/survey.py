"""The generated-program sweeps: what the front end says to every cell of a matrix.

A sweep module generates programs whose functions are the cells of a matrix
(an argument source at a parameter slot, a tuple element at a position, ...).
The table beside it, `<sweep>.expected.json`, holds each cell's verdict -- "ok"
or the error -- and its warnings. The corpus pins the cells somebody thought
to write; a sweep shows every cell a change of the front end moves.

Many cells share one program. An error stops the analysis of the module, so a
refused cell is found by its line, left out, and the rest analyzed again; the
tests know the refused cells from the table and give each a program of its own.

A row (the cells that differ in the last part of their name) whose LEAD cell
is refused has only that cell in the table: the source cannot produce the type
at all, and the other cells would repeat it.
"""

from __future__ import annotations

import json
import re
from collections import defaultdict
from pathlib import Path
from typing import Callable, NamedTuple

import fork_compile
from tpyc.compiler import Compiler
from tpyc.diagnostics import SemanticError, format_diagnostics

HERE = Path(__file__).resolve().parent
LIB_DIRS = [HERE.parents[1] / "lib" / "tpy"]
OK = "ok"

# A type under construction prints an id that counts allocations over the
# whole compilation, so it differs with the cells that share the program.
_INSTANCE = re.compile(r"#\d+")

Row = list[str]  # [verdict, warnings joined by " | "]


class Built(NamedTuple):
    text: str
    # Per cell, the line ranges whose diagnostics are the cell's.
    spans: dict[str, list[tuple[int, int]]]


class Sweep(NamedTuple):
    name: str
    # program name -> its cells, in emission order
    programs: Callable[[], dict[str, list[str]]]
    # (program name, the cells to emit) -> the program
    build: Callable[[str, list[str]], Built]
    # The last part of a lead cell's name; None: every cell stands alone.
    lead: str | None = None

    @property
    def table_path(self) -> Path:
        return HERE / f"{self.name}.expected.json"

    def table(self) -> dict[str, Row]:
        return json.loads(self.table_path.read_text())

    def lead_of(self, cell: str) -> str | None:
        return None if self.lead is None else f"{cell.rsplit('__', 1)[0]}__{self.lead}"

    def in_table(self, cell: str, table: dict[str, Row]) -> bool:
        """Whether `table` holds `cell`, by the verdict of its row's lead cell
        (some rows have none)."""
        lead = self.lead_of(cell)
        return lead in (None, cell) or table.get(lead, [OK])[0] == OK

    def write_table(self, table: dict[str, Row]) -> None:
        self.table_path.write_text("{\n" + ",\n".join(
            f"{json.dumps(cell)}: {json.dumps(row)}" for cell, row in sorted(table.items())) + "\n}\n")


def front_end_facts(compiler: Compiler, run: Callable) -> dict:
    """The program's diagnostics as plain data: `crash` for an exception that
    is no diagnostic, `error` as (line, message), `warnings` as a list of
    those. Line 0 stands for no location."""
    try:
        modules = run()
    except SemanticError as exc:
        return {"crash": None, "error": (_line(exc), str(exc)), "warnings": []}
    except Exception as exc:  # noqa: BLE001 -- a crash is a verdict
        return {"crash": str(exc), "error": None, "warnings": []}
    found: dict[str, list[tuple[int, str]]] = defaultdict(list)
    for diag, _text in format_diagnostics(compiler, modules):
        found[diag.level.value].append((_line(diag), str(diag.message)))
    return {"crash": None, "error": next(iter(found["error"]), None),
            "warnings": found["warning"]}


def _line(located: object) -> int:
    return getattr(getattr(located, "loc", None), "line", 0) or 0


def _analyze(entry: Path, fork: bool) -> dict:
    if fork:
        reply = fork_compile.compile_forked(fork_compile.request(
            front_end_facts, entry, (), default_int="int32", lib_dirs=LIB_DIRS))
        if reply is not None:
            return fork_compile.result(reply)
    compiler = Compiler(entry, default_int="int32", lib_dirs=LIB_DIRS)
    return front_end_facts(compiler, compiler.compile)


def _text(message: str) -> str:
    return _INSTANCE.sub("#N", message.strip().split("\n")[0])


def survey(sweep: Sweep, program: str, cells: list[str], work_dir: Path,
           fork: bool = True) -> dict[str, Row]:
    """The rows of `cells`, all of `program`. A refused lead cell answers for
    its whole row."""
    out: dict[str, Row] = {}
    active = list(cells)
    path = work_dir / (re.sub(r"\W", "_", program) + ".py")
    while active:
        built = sweep.build(program, active)
        path.write_text(built.text)
        facts = _analyze(path, fork)
        if facts["crash"] is not None:
            if len(active) == 1:
                out[active[0]] = ["crash: " + _text(facts["crash"]), ""]
                break
            # A crash names no line: halve the program until it names a cell.
            half = len(active) // 2
            for part in (active[:half], active[half:]):
                out.update(survey(sweep, program, part, work_dir, fork))
            break
        if facts["error"] is None:
            for cell in active:
                # Only a cell alone in its program may own what has no line.
                out[cell] = [OK, " | ".join(
                    _text(message) for line, message in facts["warnings"]
                    if _within(line, built.spans[cell]) or (not line and len(active) == 1))]
            break
        line, message = facts["error"]
        owners = [c for c in active if _within(line, built.spans[c])]
        if len(owners) != 1:
            # What the cells share is refused, so none of them has an answer.
            out.update((cell, [_text(message), ""]) for cell in active)
            break
        [owner] = owners
        out[owner] = [_text(message), ""]
        active = [c for c in active if c != owner and sweep.lead_of(c) != owner]
    return out


def _within(line: int, spans: list[tuple[int, int]]) -> bool:
    return any(lo <= line <= hi for lo, hi in spans)
