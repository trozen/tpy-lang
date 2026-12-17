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

from ..macro_api import FunctionMacroContext, MacroError, _handover_refusal
from ..diagnostics import SemanticError
from ..facts import FactError
from .name_alloc import install_handles
from ..parse.nodes import LinkedDefHandedOver, check_handover, unshare

if TYPE_CHECKING:
    from ..parse.nodes import TpyFunction, TpyRecord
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
    # Where this def's macro errors point, decided once: the def, or its
    # class for a method a class macro built with `ast.function` (no line).
    at = func.loc or (record.loc if record is not None else None)
    # Reverse so the innermost decorator runs first (outer(inner(f))).
    for qname, kwargs in reversed(func.pending_macros):
        parts = qname.rsplit(".", 1)
        if len(parts) != 2:
            raise SemanticError(f"Invalid macro name '{qname}'", at)
        mod_name, fn_name = parts
        macro_fn = registry.get_function_macro(mod_name, fn_name)
        if macro_fn is None:
            raise SemanticError(f"Unknown function macro '{qname}'", at)
        fmctx = FunctionMacroContext(ctx, func, module_qname, loc=at,
                                     module_data=module_data, record=record)
        try:
            with macro_running():
                macro_fn(fmctx, **kwargs)
            # The body a macro left is handed over: no def in it may carry
            # a link only declarations make.
            try:
                check_handover(func.body or [])
            except LinkedDefHandedOver as e:
                raise _handover_refusal(fn_name, at, e) from None
            install_handles(ctx.name_allocator, func, at)
        except MacroError as e:
            raise SemanticError(str(e), e.loc or at) from e
        except (SemanticError, FactError):
            raise
        except Exception as e:
            raise SemanticError(
                f"{qname}(): function macro raised {type(e).__name__}: {e}",
                at) from e
        # Each macro's edits may place one node at several positions or
        # build `Assign(Name, v)`; the next macro sees the canonical body.
        unshare(func)
