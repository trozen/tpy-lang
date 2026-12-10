"""A function macro that makes the function rebind a module name."""
__tpy__ = {"mod": "macro"}
from tpyc.macro_api import ast, function_macro


@function_macro
def rebind_conv(ctx):
    ctx.body[:] = ast.quote("global conv\nconv = int")
