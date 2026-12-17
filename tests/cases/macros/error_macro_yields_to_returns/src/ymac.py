"""Turns every top-level `yield v` of the body into `return v`."""
__tpy__ = {"mod": "macro"}
from tpyc.macro_api import ast, function_macro


@function_macro
def yields_to_returns(ctx):
    ctx.body[:] = [ast.return_(s.value) if type(s).__name__ == "TpyYield"
                   else s for s in ctx.body]
