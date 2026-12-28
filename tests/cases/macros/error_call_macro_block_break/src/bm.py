__tpy__ = {"mod": "macro"}
# The macro this case calls.
from tpyc.macro_api import ast, call_macro


@call_macro
def stop_at(ctx, x):
    """Ends the caller's loop when the argument is large."""
    return ast.block(ast.quote("if A > 3:\n    break",
                               names={"A": ctx.bind(x)}))
