"""What destroying a started generator or coroutine frame may run.

One fact per generator / async function,
`FunctionInfo.frame_close_runs_user_code`: destroying a started frame may
run user code when the body has a `finally` or `with` around a suspension
point, or when the frame may hold, across a suspension, a value whose
destruction may -- a local, an owned parameter, the source of a loop that
suspends, an awaited coroutine (`TpyType.drop_runs_user_code`, which reads
this fact back for a held generator or coroutine).

The body's materials are stamped when the body is analyzed; the fact is
decided once every body of the import component is analyzed, as a least
fixed point over its resumable bodies (a generator holding a frame of itself
adds nothing) on the shared group solve (`tpyc.facts.solving`). A resumable
function whose body is never analyzed gets yes then.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..parse import TpyForEach, TpyNestedDef, TpyStmt, TpyTry, TpyWith
from ..parse.nodes import stmt_has_any_suspension, stmts_have_any_suspension
from ..facts import at_seal, is_published, provides, solving
from ..identity_map import IdentitySet
from ..typesys import FunctionInfo, OwnType, TypeParamRef, unwrap_ref_type
from .context import PHASE_REGISTER_SIGNATURES

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable

    from ..parse import TpyFunction
    from ..typesys import TpyType
    from .context import SemanticContext


def stamp_close_materials(ctx: 'SemanticContext', func: 'TpyFunction',
                          fi: 'FunctionInfo') -> None:
    """Record, at the end of a generator or async body's analysis, what the
    close fact reads besides the frame locals, and queue the function for
    the module-end decision."""
    sources: list['TpyType | None'] = []
    fi.frame_cleanup_at_suspension = _walk(ctx, func.body, sources)
    fi.frame_loop_source_types = tuple(sources)
    ctx.frame_close_fis.append(fi)


def _walk(ctx: 'SemanticContext', stmts: list[TpyStmt],
          sources: list['TpyType | None']) -> bool:
    cleanup = False
    for s in stmts:
        if isinstance(s, TpyNestedDef):
            continue
        if isinstance(s, TpyTry) and s.finally_body and (
                stmts_have_any_suspension(s.try_body)
                or stmts_have_any_suspension(s.else_body)
                or any(stmts_have_any_suspension(h.body)
                       for h in s.handlers)):
            cleanup = True
        if isinstance(s, TpyWith) and stmts_have_any_suspension(s.body):
            cleanup = True
        if isinstance(s, TpyForEach) and stmt_has_any_suspension(s):
            sources.append(ctx.get_expr_type(s.iterable))
        for body in s.sub_bodies():
            cleanup = _walk(ctx, body, sources) or cleanup
    return cleanup


def _owned_param_type(t: 'TpyType') -> 'TpyType | None':
    """What a frame owns of a parameter of type `t`: a moved-in `Own[T]` or
    a value; a reference type it only borrows."""
    t = unwrap_ref_type(t)
    if isinstance(t, OwnType):
        return t.wrapped
    if t.is_value_type() or isinstance(t, TypeParamRef):
        return t
    return None


def _close_runs_user_code(fi: 'FunctionInfo') -> bool:
    if fi.frame_locals is None:
        return True
    if fi.frame_cleanup_at_suspension:
        return True
    held: list['TpyType | None'] = [t for _, t in fi.frame_locals]
    held += fi.frame_loop_source_types
    for p in fi.params:
        owned = _owned_param_type(p.type)
        if owned is not None:
            held.append(owned)
    if any(t is None or unwrap_ref_type(t).drop_runs_user_code()
           for t in held):
        return True
    return any(sub is None or sub.root.frame_close_runs_user_code is not False
               for sub in fi.frame_subframes or ())


@provides(FunctionInfo.frame_close_runs_user_code)
def decide_frame_close(contexts: 'Iterable[SemanticContext]',
                       fis: 'list[FunctionInfo]',
                       resumable: 'Iterable[FunctionInfo]',
                       where: 'Callable[[FunctionInfo], str]') -> None:
    """Decide and publish the fact for every generator and coroutine of an
    import component, once all its bodies are analyzed: start from no, and
    turn a function yes when what it holds says so, until nothing changes.
    `contexts` are the component members'; `resumable` is every generator /
    coroutine the component declares; one whose body was never analyzed
    (`fis` holds the analyzed ones) gets yes."""
    # Input seal: every member's bodies are analyzed (their close materials
    # stamped), and the component's `bodies` seal has not passed.
    assert all(ctx.completed_phase == PHASE_REGISTER_SIGNATURES
               for ctx in contexts), [ctx.completed_phase for ctx in contexts]
    roots = list(IdentitySet(fi.root for fi in fis))
    analyzed = IdentitySet(roots)
    fact = FunctionInfo.frame_close_runs_user_code
    with at_seal(where):
        for fi in resumable:
            root = fi.root
            if root not in analyzed and not is_published(root, fact):
                fact.publish(root, True)
    attr = fact.attr
    with solving((fact,), roots, lambda _fi: {attr: False}, where) as work:
        work.solve(lambda fi: {attr: _close_runs_user_code(fi)})
        work.publish_all()
