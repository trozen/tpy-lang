__tpy__ = {"mod": "macro"}
# `tname(x)`: the name of the argument's type, read off the argument.
from tpyc.macro_api import CallMacroContext, Expr, ast, call_macro


@call_macro
def tname(ctx, arg=None) -> Expr:
    if not isinstance(ctx, CallMacroContext):
        return type(ctx).__name__
    return ast.str_lit(arg.type.name)
