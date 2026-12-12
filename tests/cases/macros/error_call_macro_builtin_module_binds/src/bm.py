__tpy__ = {"mod": "macro"}
# The misuse macro(s) this case calls.
from tpyc.macro_api import ast, call_macro


def len(x):
    return 42


@call_macro
def own_len(ctx, a=None):
    """The builtin `len`, which this module binds itself."""
    return ast.call(ctx.builtin("len"), [a.expr])
