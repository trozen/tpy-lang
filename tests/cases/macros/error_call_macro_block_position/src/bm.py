__tpy__ = {"mod": "macro"}
# The macro this case calls.
from tpyc.macro_api import ast, call_macro


@call_macro
def clamp(ctx, x):
    """`min(x, 10)`, with statements."""
    v = ast.fresh_tmp("v")
    return ast.block(ast.quote("v = A\nif v > 10:\n    v = 10",
                               names={"v": v, "A": x.expr}), ast.name(v))
