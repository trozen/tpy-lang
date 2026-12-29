"""A whole program: first the bodies as blocks, then what a call of each function does,
then the answers about each one."""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import dataclass

from tpy_mir import Gathered, MirBody, MirResult, Summary
from tpy_thir import (
    Change, FuncId, FunctionDecl, Global, Path, Program, Store, index_of, walk,
)

from .blocks import blocks
from .does import Doing
from .errors import NotAnalyzed
from .moves import moves
from .saves import Operands
from .slots import slots
from .storage import storage
from .summaries import summaries


@dataclass(frozen=True)
class Analysis:
    """What the analysis finds out about a program.

      `results`: for every function with a body, what an output needs beside THIR.
      `bodies`: the same functions as blocks, for a look at them only.
    """
    results: Mapping[FuncId, MirResult]
    bodies: tuple[MirBody, ...]


def analyze(program: Program) -> Analysis:
    """The program has to be numbered and checked. Raises `Gaps` with everything in it
    that no pass knows."""
    index = index_of(program)
    doing = Doing(program, index)
    functions = index.written
    gaps = Gathered()
    for g in program.globals:
        with gaps.within(None):
            if g.place.owner is not None:
                raise NotAnalyzed(f"{g.place.name}, a variable of a class,")
            if g.bindings:
                raise NotAnalyzed(f"{g.place.name}, a native variable,")
    found = [blocks(index, fn, doing.refused, gaps) for fn in functions]
    gaps.tell()
    summaries(functions, doing)
    results = {}
    for fn, body in zip(functions, found, strict=True):
        assert body is not None
        effects = doing.effects(doing.calls[fn.id])
        results[fn.id] = MirResult(Summary(effects, frozenset(_lines(fn))))
        ran = Operands(doing, fn, results[fn.id])
        variables = slots(fn, results[fn.id])
        seen = storage(doing, fn, variables, ran, results[fn.id])
        moves(index, fn, body, seen, variables.within, ran, results[fn.id])
        ran.tell()
    return Analysis(results, tuple(b for b in found if b is not None))


def _lines(fn: FunctionDecl) -> Iterator[tuple[Path, Change, int]]:
    for n in walk(fn.statements):
        if (isinstance(n, Store) and isinstance(n.place, Global)
                and n.number is not None and n.number in fn.lines):
            yield Path(n.place), Change.REPLACES, fn.lines[n.number]
