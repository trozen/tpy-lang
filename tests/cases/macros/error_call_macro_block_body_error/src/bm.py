__tpy__ = {"mod": "macro"}
# The macros this case calls.
from tpyc.macro_api import ast, call_macro


@call_macro
def label(ctx, x):
    """Adds a text to its argument."""
    t = ast.fresh_tmp("t")
    return ast.block(ast.quote("t = A + ':'",
                               names={"t": t, "A": ctx.bind(x)}))


@call_macro
def show(ctx, x):
    """Uses `label` in a block of its own."""
    return ast.block([ast.expr_stmt(
        ast.call(ctx.caller_ref("label"), [ctx.bind(x)]))])
