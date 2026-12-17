"""A function macro that keeps the first body line (error_body_unknown_type_kept)."""
__tpy__ = {"mod": "macro"}
from tpyc.macro_api import ast, function_macro


@function_macro
def keep_first(ctx):
    ctx.body[1:] = ast.quote("return 7")
