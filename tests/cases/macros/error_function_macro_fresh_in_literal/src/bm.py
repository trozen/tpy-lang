__tpy__ = {"mod": "macro"}
# The misuse macro(s) this case calls.
from tpyc.macro_api import ast, function_macro


@function_macro
def fresh_as_text(ctx):
    """A generated name put into a string literal."""
    ctx.body.insert(0, ast.expr_stmt(ast.str_lit(ast.fresh_tmp("x"))))
