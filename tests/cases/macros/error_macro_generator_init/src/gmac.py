"""Appends `yield 0` to the body."""
__tpy__ = {"mod": "macro"}
from tpyc.macro_api import ast, function_macro


@function_macro
def add_yield(ctx):
    ctx.body.extend(ast.quote("yield 0"))
