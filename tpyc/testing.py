"""Compile helpers the compiler's unit tests share."""

from __future__ import annotations

import re
import sys
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest

from . import get_lib_dir
from .compiler import CompiledModule, Compiler
from .diagnostics import NotSupportedYet
from .parse.nodes import (TpyExpr, TpyIntLiteral, TpyStmt, TpyStrLiteral, walk_body_stmts,
                          walk_expr_tree)

_STDLIB_DIRS = [get_lib_dir() / "tpy"]

# A test of the build, the run or the generated C++ of a program: it must fail,
# and only because the backend refused the program (the root conftest's
# `pytest_runtest_makereport`). Once it passes, the mark goes.
needs_backend = pytest.mark.needs_backend

_ERROR = re.compile(r"\berror: .*|^Traceback .*", re.MULTILINE)


def is_refusal(line: str) -> bool:
    """Whether a line of the output is an error of `NotSupportedError`:
    `prog.py:3: error: compiling a class is not supported yet`. Errors of the
    front end may end alike, or quote one, but do not start so."""
    place, _, message = line.rstrip().partition("error: ")
    return (not place.endswith("warning: ") and message.startswith("compiling ")
            and message.endswith(" is not supported yet"))


def said_by(error: BaseException) -> str:
    """The text of `error`, a refusal with its line as the compiler prints it."""
    return error.format() if isinstance(error, NotSupportedYet) else str(error)


def refusal_problem(output: str) -> str | None:
    """None when the one thing wrong in `output` is the backend's refusal."""
    errors = _ERROR.findall(output)
    others = [e for e in errors if not is_refusal(e)]
    if others:
        return f"an error that is not the backend's refusal: {others[0]}"
    return None if errors else "a failure without the backend's refusal"


@contextmanager
def whole_stack() -> Iterator[None]:
    """As much recursion as `tpyc` itself has, under the test runner."""
    limit, depth, frame = sys.getrecursionlimit(), 0, sys._getframe()
    while frame is not None:
        depth, frame = depth + 1, frame.f_back
    sys.setrecursionlimit(limit + depth)
    try:
        yield
    finally:
        sys.setrecursionlimit(limit)


def count_calls(run: Callable[[], object]) -> int:
    """How many Python calls `run` makes: a cost no other load on the
    machine changes."""
    calls = 0

    def count(_frame, event, _arg):
        nonlocal calls
        if event == "call":
            calls += 1

    with whole_stack():
        sys.setprofile(count)
        try:
            run()
        finally:
            sys.setprofile(None)
    return calls


def _compile(source: str, extra_lib_dirs: Iterable[Path] | None = None,
             default_int: str = "int32") -> tuple[Compiler, list[CompiledModule]]:
    """`source` analyzed as a program's entry module."""
    dirs = list(extra_lib_dirs or []) + _STDLIB_DIRS
    compiler = Compiler.from_source(source, lib_dirs=dirs,
                                    default_int=default_int)
    return compiler, compiler.compile()


def _entry(modules: Iterable[CompiledModule]) -> CompiledModule:
    return [m for m in modules if m.is_entry_point][0]


def analysis_lines(compiler: Compiler, module: CompiledModule) -> list[str]:
    """What sema decided about `module`, one line per fact in source order:
    the module inits its imports run, what its names are bound to, its
    signatures, and the type of every expression."""
    out = [f"init {t}" for t in compiler.module_info(module.name).init_callees()]
    for name, cell in sorted(module.module_attributes.items()):
        b = cell.binding
        out.append(f"{name} = {b.kind} {b.defining_module}.{b.canonical_name}")

    def typed(expr: TpyExpr) -> bool:
        value = expr.value if isinstance(expr, (TpyIntLiteral, TpyStrLiteral)) else ""
        out.append(f"{type(expr).__name__} {value}: {module.analyzer.get_expr_type(expr)}")
        return True

    def body(stmts: list[TpyStmt]) -> None:
        walk_body_stmts(stmts, lambda e: walk_expr_tree(e, typed), lambda s: None,
                        nested_defs=True)

    methods = [m for r in module.ast.records for m in r.methods]
    for fn in (*module.ast.functions, *methods):
        out.append(f"def {fn.name}({[(name, str(t)) for name, t in fn.params]})"
                   f" -> {fn.return_type}")
        body(fn.body or [])
    body(module.ast.top_level_stmts)
    return out
