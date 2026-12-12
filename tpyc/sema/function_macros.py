"""Function-macro application phase.

Runs in the expansion step of an import component's close
(`SemanticAnalyzer.expand_bodies`), alongside builder-trace expansion:
after every member's signatures are registered (params / return types
resolved) and before any body is type-checked, so a macro's body mutations are seen by
sema. Resolves `@function_macro` decorators and invokes them with a
`FunctionMacroContext`.

Lives on the sema side (like `macros.py`) because the macro API exposes
sema state -- resolved param/return types, registry lookups -- that the
resolver needs.
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

from ..macro_state import macro_running

from ..macro_api import (
    FunctionMacroContext, PostSemaFunctionMacroContext, MacroError,
)
from ..diagnostics import SemanticError
from ..facts import FactError
from ..identity_map import IdentityMap, IdentitySet
from .name_alloc import install_handles
from ..parse.nodes import (
    TpyAssign, TpyDelVar, TpyName, TpyNamedExpr, unshare, walk_body_stmts,
    walrus_bindings, written_names,
)

if TYPE_CHECKING:
    from ..parse.nodes import SourceLocation, TpyFunction, TpyRecord, TpyStmt
    from .context import SemanticContext


def run_function_macros(
    func: 'TpyFunction', ctx: 'SemanticContext', module_qname: str,
    module_data: 'Any' = None, record: 'TpyRecord | None' = None,
) -> None:
    """Resolve and apply `@function_macro` decorators on `func` in place.

    `module_data` is the enclosing module's opaque plugin payload
    (`TpyModule.macro_data`), surfaced to each macro as `ctx.module_data`.
    `record` is the enclosing record when `func` is a method (surfaced as
    `ctx.self_type`); None for free functions.

    No-op when the function carries no pending macros.
    """
    if not func.pending_macros:
        return
    registry = ctx.macro_registry
    if registry is None:
        raise SemanticError(
            f"function '{func.name}' uses a macro decorator but no macro "
            f"registry is available", func.loc)
    # Reverse so the innermost decorator runs first (outer(inner(f))).
    for qname, kwargs in reversed(func.pending_macros):
        parts = qname.rsplit(".", 1)
        if len(parts) != 2:
            raise SemanticError(f"Invalid macro name '{qname}'", func.loc)
        mod_name, fn_name = parts
        macro_fn = registry.get_function_macro(mod_name, fn_name)
        if macro_fn is None:
            raise SemanticError(f"Unknown function macro '{qname}'", func.loc)
        fmctx = FunctionMacroContext(ctx, func, module_qname, loc=func.loc,
                                     module_data=module_data, record=record)
        try:
            with macro_running():
                macro_fn(fmctx, **kwargs)
            install_handles(ctx.name_allocator, func, func.loc)
        except MacroError as e:
            raise SemanticError(str(e), e.loc or func.loc) from e
        except (SemanticError, FactError):
            raise
        except Exception as e:
            raise SemanticError(
                f"{qname}(): function macro raised {type(e).__name__}: {e}",
                func.loc) from e
        # Each macro's edits may place one node at several positions or
        # build `Assign(Name, v)`; the next macro sees the canonical body.
        unshare(func)


def run_deferred_sema_macros(
    func: 'TpyFunction', ctx: 'SemanticContext', module_qname: str,
    module_data: 'Any' = None, record: 'TpyRecord | None' = None,
) -> None:
    """Drain callbacks registered via ctx.defer_until_sema_complete on `func`,
    AFTER its body has been type-checked (post pass 7).

    Each callback gets a PostSemaFunctionMacroContext with inferred-type
    access. Drains the list before iterating so a callback that re-defers is
    a hard error (mirrors the class-macro deferred runner) rather than a
    silent loop. No-op when nothing was deferred.
    """
    callbacks = func.pending_deferred_sema_macros
    if not callbacks:
        return
    func.pending_deferred_sema_macros = []
    before = _BindingFacts(func.body or [])
    for callback in callbacks:
        pmctx = PostSemaFunctionMacroContext(
            ctx, func, module_qname, module_data=module_data, record=record)
        try:
            callback(pmctx)
            install_handles(ctx.name_allocator, func, func.loc)
        except MacroError as e:
            raise SemanticError(str(e), e.loc or func.loc) from e
        except (SemanticError, FactError):
            raise
        except Exception as e:
            raise SemanticError(
                f"deferred sema macro raised {type(e).__name__}: {e}",
                func.loc) from e
        if func.pending_deferred_sema_macros:
            raise SemanticError(
                "deferred sema macro registered another deferred callback "
                "(not supported)", func.loc)
    _refuse_new_bindings(before, _BindingFacts(func.body or []), func)


class _BindingFacts:
    """Every statement of a body (nested defs' bodies included) with the
    number of positions it holds and the names it binds, and every walrus
    in it. The maps hold their nodes, so a statement a callback drops
    cannot hand its identity to one it adds."""

    def __init__(self, body: 'list[TpyStmt]') -> None:
        self.order: list[TpyStmt] = []
        self.count: IdentityMap[TpyStmt, int] = IdentityMap()
        self.bound: IdentityMap[TpyStmt, frozenset[str]] = IdentityMap()
        self.walrus: IdentitySet[TpyNamedExpr] = IdentitySet()

        def visit(stmt: 'TpyStmt') -> None:
            seen = self.count.get(stmt, 0)
            self.count[stmt] = seen + 1
            if seen:
                return
            self.order.append(stmt)
            # A `del` releases a name and binds none: it needs no binding
            # facts, so an added one is analyzed as any other statement.
            self.bound[stmt] = (frozenset() if isinstance(stmt, TpyDelVar)
                                else frozenset(written_names(stmt)))
            self.walrus.update(walrus_bindings(stmt))

        walk_body_stmts(body, lambda _e: None, visit, nested_defs=True)


def _refuse_new_bindings(before: _BindingFacts, after: _BindingFacts,
                         func: 'TpyFunction') -> None:
    """A name binding a deferred callback added -- a new binding statement
    or walrus, an analyzed binding statement placed a second time or
    binding a name it did not, a name-target `Assign` -- has no binding
    facts: sema decides each one as it analyzes the body. A binding the
    callback removed leaves no node without facts."""
    for stmt in after.order:
        bound = after.bound[stmt]
        loc = stmt.loc or func.loc
        if isinstance(stmt, TpyAssign) and isinstance(stmt.target, TpyName):
            _refuse_bind(stmt.target.name, loc)
        if stmt not in before.count:
            added = bound
        elif after.count[stmt] > before.count[stmt]:
            added = bound
        else:
            added = bound - before.bound[stmt]
        if added:
            _refuse_bind(sorted(added)[0], loc)
        for walrus in walrus_bindings(stmt):
            if walrus not in before.walrus:
                _refuse_bind(walrus.target, walrus.loc or loc)


def _refuse_bind(name: str, loc: 'SourceLocation | None') -> None:
    raise SemanticError(
        f"a deferred sema macro cannot bind '{name}': the body is already "
        f"analyzed; write the binding in the macro itself", loc)
