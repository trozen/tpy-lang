__tpy__ = {"mod": "macro"}
# The macro this case calls.
from tpyc.macro_api import ast, call_macro


@call_macro
def root(ctx, x):
    """A block that imports what it uses (`macro_deps` is for that)."""
    return ast.block(ast.quote("import math\nmath.sqrt(A)",
                               names={"A": x.expr}))
