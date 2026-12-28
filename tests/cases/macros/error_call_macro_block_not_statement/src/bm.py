__tpy__ = {"mod": "macro"}
# The macro this case calls.
from tpyc.macro_api import ast, call_macro


@call_macro
def run(ctx, x):
    """A block given the argument itself, no statement of it."""
    return ast.block([x.expr])
