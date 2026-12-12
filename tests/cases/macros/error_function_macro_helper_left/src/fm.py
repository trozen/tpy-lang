__tpy__ = {"mod": "macro"}
# A function macro writing a helper handle into a string literal.
from tpyc.macro_api import Helper, ast, function_macro


@function_macro
def bad_fm(ctx):
    ctx.body.insert(0, ast.expr_stmt(ast.str_lit(Helper("h", "h"))))
