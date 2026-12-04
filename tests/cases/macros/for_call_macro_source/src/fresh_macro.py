__tpy__ = {"mod": "macro"}
# `m_id(x)` expands to `x`; under CPython it returns its argument.
from tpyc.macro_api import CallMacroContext, Expr, call_macro


@call_macro
def m_id(ctx, a=None) -> Expr:
    if not isinstance(ctx, CallMacroContext):
        return ctx
    return a.expr
