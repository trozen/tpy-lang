__tpy__ = {"mod": "macro"}
# The macro this case calls.
from tpyc.macro_api import ast, call_macro


@call_macro
def bump(ctx, x):
    """Adds one to its argument in place."""
    return ast.block(ast.quote("A += 1\np(A)",
                               names={"p": ctx.builtin("print"),
                                      "A": ctx.bind(x)}))
