__tpy__ = {"mod": "macro"}
# The macro this case calls.
from tpyc.macro_api import ast, call_macro


@call_macro
def add(ctx, x):
    """`x + <a block>`."""
    return ast.binop(x.expr, "+", ast.block([], x.expr))
