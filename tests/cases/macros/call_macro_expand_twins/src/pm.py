__tpy__ = {"mod": "macro"}
# `m_id(x)` expands to `x`; under CPython it returns its argument.
from tpyc.macro_api import CallMacroContext, Expr, ast, call_macro


@call_macro
def m_id(ctx, a=None) -> Expr:
    if not isinstance(ctx, CallMacroContext):
        return ctx
    return a.expr


@call_macro
def discard(ctx, a=None) -> Expr:
    """`discard(e)` drops `e` and expands to `5`; under CPython it returns 5."""
    if not isinstance(ctx, CallMacroContext):
        return 5
    return ast.int_lit(5)
