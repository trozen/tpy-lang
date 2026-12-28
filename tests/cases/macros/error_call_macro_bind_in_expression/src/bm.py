__tpy__ = {"mod": "macro"}
# The macro this case calls.
from tpyc.macro_api import ast, call_macro


@call_macro
def double(ctx, x):
    """An expression that reads a bound argument twice."""
    a = ctx.bind(x)
    return ast.binop(a, "+", a)
