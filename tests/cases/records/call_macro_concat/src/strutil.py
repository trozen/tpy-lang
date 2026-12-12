"""Test macro module with a concat call-site macro: a syntax macro that
picks the `part` / `quoted` overload set by the `quote_str` constant and
lets overload resolution pick each operand's leg."""
__tpy__ = {"mod": "macro"}
from tpyc.macro_api import call_macro, CallMacroContext, MacroArg, ast, Expr, macro_deps

macro_deps("strparts")


@call_macro
def concat(
    ctx: CallMacroContext, *args: MacroArg,
    sep: str = " ", quote_str: bool = False,
) -> Expr:
    """Concatenate string representations of arguments with separator."""
    if not args:
        return ast.str_lit("")
    if len(args) == 1:
        return args[0].expr
    leg = "quoted" if quote_str else "part"
    parts = [ast.method_call(ctx.module("strparts"), leg, [a.expr])
             for a in args]
    sep_expr = ast.str_lit(sep)
    result = parts[0]
    for p in parts[1:]:
        result = ast.binop(result, "+", ast.binop(sep_expr, "+", p))
    return result
