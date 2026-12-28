__tpy__ = {"mod": "macro"}
# The macro this case calls.
from tpyc.macro_api import ast, call_macro


@call_macro
def stop_at(ctx, x):
    """Leaves the calling function when the argument is large."""
    return ast.block(ast.quote("if A > 3:\n    return",
                               names={"A": ctx.bind(x)}))
