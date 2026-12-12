__tpy__ = {"mod": "macro"}
# The misuse macro this case calls.
from tpyc.macro_api import ast, call_macro


@call_macro
def fresh_comp(ctx):
    """`len([x for x in [1, 2]])` with a generated comprehension variable."""
    return ast.call(ctx.builtin("len"), [ast.quote_expr(
        "[x for x in [1, 2]]", names={"x": ast.fresh_tmp("x")})])
