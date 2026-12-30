"""A whole program: first the bodies as blocks, then what a call of each function does,
then the answers about each one."""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import dataclass, replace

from tpy_mir import Gathered, MirBody, MirResult, Summary
from tpy_thir import (
    AnyPath, Change, ClassType, FuncId, FunctionDecl, FunctionKind, Path, Program, Store, index_of,
    walk,
)

from .blocks import blocks, plain_classes
from .does import Doing
from .errors import NotAnalyzed
from .leading import leading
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
            if isinstance(g.type, ClassType):
                raise TypeError(f"an object that no variable holds, only {g.place} names it")
    plain = plain_classes(index)
    found = [blocks(index, fn, plain, doing.refused, gaps) for fn in functions]
    gaps.tell()
    summaries(functions, doing)
    results = {}
    for fn, body in zip(functions, found, strict=True):
        assert body is not None
        result = MirResult()
        variables = slots(doing, fn, gaps, result)
        if fn.id in gaps.functions:
            continue
        ran = Operands(doing, fn, result)
        seen = storage(doing, fn, variables, ran, result)
        moves(index, fn, body, seen, variables.within, ran, result)
        ran.tell()
        if fn.kind is FunctionKind.INIT:
            result = replace(result, leading=leading(index, fn, result))
        results[fn.id] = result
    gaps.tell()
    return Analysis(results, tuple(b for b in found if b is not None))


def summarize(program: Program) -> dict[FuncId, Summary]:
    """What a call of each function with a body does, in words. That names all that the call can
    reach, and no output reads it: so it is worked out only for whoever wants to look at it."""
    index = index_of(program)
    doing = Doing(program, index)
    summaries(index.written, doing)
    return {fn.id: Summary(doing.effects(doing.calls[fn.id]), frozenset(_lines(doing, fn)))
            for fn in index.written}


def _lines(doing: Doing, fn: FunctionDecl) -> Iterator[tuple[Path | AnyPath, Change, int]]:
    for n in walk(fn.statements):
        if isinstance(n, Store) and n.number is not None and n.number in fn.lines:
            for p in doing.shared.told(doing.refers(fn).held(n.place)):
                yield p, Change.REPLACES, fn.lines[n.number]
