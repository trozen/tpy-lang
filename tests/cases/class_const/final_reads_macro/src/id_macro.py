__tpy__ = {"mod": "macro"}
# `same(x)` expands to `x`.
from tpyc.macro_api import CallMacroContext, Expr, MacroArg, call_macro


@call_macro
def same(ctx: CallMacroContext, arg: MacroArg | None = None) -> Expr:
    if arg is None:
        return ctx
    return arg.expr
