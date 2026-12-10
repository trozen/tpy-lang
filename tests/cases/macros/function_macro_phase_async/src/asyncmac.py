"""A function macro that replaces a body with quoted source."""
__tpy__ = {"mod": "macro"}
from tpyc.macro_api import ast, function_macro


@function_macro
def replace_body(ctx, *, source: str):
    ctx.body[:] = ast.quote(source)
