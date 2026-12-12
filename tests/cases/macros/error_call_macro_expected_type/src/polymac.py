"""A call macro that would pick a literal kind from its destination's type."""
__tpy__ = {"mod": "macro"}
from tpyc.macro_api import call_macro, CallMacroContext, MacroArg, ast, Expr


@call_macro
def poly(ctx: CallMacroContext, arg: MacroArg) -> Expr:
    t = ctx.expected_type
    if t is not None and t.is_bool:
        return ast.bool_lit(arg.expr.value == "true")
    return ast.str_lit(arg.expr.value)
