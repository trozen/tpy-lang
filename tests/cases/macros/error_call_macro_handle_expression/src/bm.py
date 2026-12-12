__tpy__ = {"mod": "macro"}
# The misuse macro(s) this case calls.
from tpyc.macro_api import ast, call_macro


@call_macro
def handle_expr(ctx):
    return ast.binop(ast.fresh_tmp("x"), "+", ast.int_lit(1))
