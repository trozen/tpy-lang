__tpy__ = {"mod": "macro"}
# The macro this case calls.
from tpyc.macro_api import ast, call_macro


@call_macro
def run(ctx, x):
    """Awaits its argument."""
    return ast.block(ast.quote("await A", names={"A": x.expr}))
