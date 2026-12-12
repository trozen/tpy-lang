__tpy__ = {"mod": "macro"}
# The misuse macro this case calls.
from tpyc.macro_api import ast, call_macro


@call_macro
def walrus_built(ctx, a=None):
    """`(t := a) + t`, a walrus the macro builds."""
    t = ast.fresh_tmp("t")
    return ast.binop(ast.walrus(t, a.expr), "+", ast.name(t))
