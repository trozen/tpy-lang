__tpy__ = {"mod": "macro"}
# The macro this case calls.
from tpyc.macro_api import ast, call_macro


@call_macro
def show(ctx, x):
    """Binds the argument's syntax, not the argument."""
    return ast.block([ast.expr_stmt(ctx.bind(x.expr))])
