"""The harness check of the operation records (`SemanticContext.operations`):
every comparison, membership test, loop and comprehension clause a compiled
module analyzed has one, and none that lowered says no rule applies."""

from collections.abc import Iterator

from tpyc.compiler import CompiledModule
from tpyc.parse import (TpyBinOp, TpyComprehensionGenerator, TpyForEach,
                        TpyStmt)
from tpyc.parse.nodes import walk_body_stmts
from tpyc.sema.context import loop_key
from tpyc.sema.operations import IDENTITY_OPS, RECORDED_OPS
from tpyc.typesys import CompareHow, Comparison, LoopHow


def _has_no_rule(record: Comparison) -> bool:
    # A union's members may have no ordering between them: the operator
    # raises when the two values are such a pair, as CPython's does.
    if record.how is CompareHow.UNION:
        return False
    return record.how is CompareHow.NO_RULE or any(
        map(_has_no_rule, record.parts + record.order_parts))


def _loops(mod: CompiledModule
           ) -> Iterator[TpyForEach | TpyComprehensionGenerator]:
    """Every loop and clause sema analyzed: not one of a dead arm."""
    typed = mod.analyzer.ctx.expr_types
    for node in typed:
        yield from getattr(node, "generators", ())
    found: list[TpyForEach] = []

    def on_stmt(stmt: TpyStmt) -> None:
        if isinstance(stmt, TpyForEach) and (
                stmt.enum_iterable is not None or stmt.iterable in typed):
            found.append(stmt)
    bodies = [mod.ast.top_level_stmts]
    bodies += [f.body for f in mod.ast.functions]
    bodies += [m.body for r in mod.ast.all_records() for m in r.methods]
    for body in bodies:
        walk_body_stmts(body, lambda e: None, on_stmt, nested_defs=True)
    yield from found


def check_operation_records(modules: list[CompiledModule]) -> None:
    """Raise for an operation of the lowered `modules` that breaks the
    rule, naming each."""
    problems = []
    for mod in modules:
        ctx = mod.analyzer.ctx
        for node in ctx.expr_types:
            if (not isinstance(node, TpyBinOp)
                    or node.op not in RECORDED_OPS - IDENTITY_OPS):
                continue
            record = ctx.operations.get(node)
            what = (None if record is not None and not _has_no_rule(record)
                    else "no record" if record is None else "no rule")
            if what is not None:
                line = node.loc.line if node.loc is not None else "?"
                problems.append(f"{mod.name}:{line}: '{node.op}': {what}")
        for loop in _loops(mod):
            steps = ctx.operations.get(loop_key(loop))
            what = ("no record" if steps is None
                    else "no __iter__ named" if steps.how is LoopHow.CALL_ITER
                    and steps.iter_fi is None else None)
            if what is not None:
                loc = loop.iterable.loc
                line = loc.line if loc is not None else "?"
                problems.append(f"{mod.name}:{line}: 'for': {what}")
    if problems:
        raise AssertionError("operation records:\n" + "\n".join(problems))
