__tpy__ = {"mod": "macro"}
# `log(msg)` expands to the caller module's `sink(msg)`.
from tpyc.macro_api import CallMacroContext, Expr, TpyCall, call_macro


@call_macro
def log(ctx, msg=None) -> Expr:
    if not isinstance(ctx, CallMacroContext):
        import sys
        return sys._getframe(1).f_globals["sink"](ctx)
    return TpyCall(func=ctx.caller_ref("sink"), args=[msg.expr])
