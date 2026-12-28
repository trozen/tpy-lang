__tpy__ = {"mod": "macro"}
# The macro this case calls.
from tpyc.macro_api import ast, call_macro


@call_macro
def local_def(ctx):
    """A block with a function of its own."""
    f = ast.fresh_tmp("f")
    return ast.block(ast.quote("def f() -> None:\n    pass\nf()",
                               names={"f": f}))
