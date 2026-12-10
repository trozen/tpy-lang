"""Inserts a copy of the parameter into the list as the body's second
statement."""
__tpy__ = {"mod": "macro"}
from tpyc.macro_api import ast, function_macro


@function_macro
def sink(ctx):
    ctx.body[1:1] = ast.quote("xs.append(v)")
