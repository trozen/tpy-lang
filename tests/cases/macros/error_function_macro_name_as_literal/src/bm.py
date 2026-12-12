__tpy__ = {"mod": "macro"}
# The misuse macro(s) this case calls.
from tpyc.macro_api import ast, function_macro


@function_macro
def mint(ctx):
    ctx.body.insert(0, ast.var_decl(ast.fresh_tmp("x"), None, ast.int_lit(1)))


@function_macro
def tok_literal(ctx):
    """Writes the generated name `mint` installed into a string literal."""
    ctx.body.insert(1, ast.expr_stmt(ast.str_lit(ctx.body[0].name)))
