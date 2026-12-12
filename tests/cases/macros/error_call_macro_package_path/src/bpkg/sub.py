__tpy__ = {"mod": "macro"}
# `m_id(x)` expands to `x`.
from tpyc.macro_api import CallMacroContext, call_macro


@call_macro
def m_id(ctx, a=None):
    if not isinstance(ctx, CallMacroContext):
        return ctx
    return a.expr
