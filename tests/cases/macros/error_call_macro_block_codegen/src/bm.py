__tpy__ = {"mod": "macro"}
# The macro this case calls.
from tpyc.macro_api import ast, call_macro


@call_macro
def show(ctx, x):
    """Prints its argument; gives no value."""
    return ast.block(ast.quote("p(A)", names={"p": ctx.builtin("print"),
                                              "A": ctx.bind(x)}))
