__tpy__ = {"mod": "macro"}
# The misuse macro this case calls.
from tpyc.macro_api import ast, call_macro


@call_macro
def paste_iterable(ctx, a=None):
    """`[x for x in a]` over the pasted argument."""
    x = ast.fresh_tmp("x")
    return ast.list_comprehension(ast.name(x),
                                  ast.comprehension_generator(x, a.expr))
